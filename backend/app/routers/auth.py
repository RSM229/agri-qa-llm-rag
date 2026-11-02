import logging
import base64
import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime, timedelta
from typing import Annotated, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
import bcrypt
import httpx
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from app.models.db_models import User, AuthBudget, SmsChallenge, RevokedToken, RegistrationInvitation
from app.services.auth_state import auth_budget, consume_budgets, reserve_sms, consume_sms, digest, insert_once
from app.config import settings
from app.database import get_db
from app.services.storage_service import StorageService

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


# Failed-password state and request budgets are shared across processes.
_LOGIN_MAX_FAILURES = 5
_LOGIN_WINDOW_SECONDS = 900


def _client_ip(request):
    peer = request.client.host if request is not None and request.client else "unknown"
    if request is None or not settings.AUTH_TRUSTED_PROXY_HOSTS:
        return peer
    # Only explicitly trusted proxy peers may supply the single, overwritten IP header.
    import socket
    import ipaddress
    trusted = set()
    for host in settings.AUTH_TRUSTED_PROXY_HOSTS:
        try:
            trusted.update(info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM))
        except OSError:
            continue
    forwarded = request.headers.get('x-forwarded-for', '')
    if peer in trusted:
        try:
            return str(ipaddress.ip_address(forwarded.strip()))
        except ValueError:
            pass
    return peer


def _failure_key(username, ip):
    window = int(time.time() // _LOGIN_WINDOW_SECONDS) * _LOGIN_WINDOW_SECONDS
    return digest('password-fail:' + username.strip().lower()[:50] + ':' + ip + ':' + str(window))


def _assert_login_allowed(db, username, ip):
    row = db.get(AuthBudget, _failure_key(username, ip))
    if row and row.expires_at > datetime.utcnow() and row.hits >= _LOGIN_MAX_FAILURES:
        raise HTTPException(status_code=429, detail="登录失败次数过多，请稍后重试", headers={"Retry-After":"900"})


def _record_login_failure(db, username, ip):
    consume_budgets(db, [('password-fail:' + username.strip().lower()[:50] + ':' + ip,
                          _LOGIN_MAX_FAILURES, _LOGIN_WINDOW_SECONDS)])


_MAX_PASSWORD_BYTES = 1024
_PASSWORD_ROUNDS = 600000


def _validate_new_password(value):
    if len(value) < 8 or len(value.encode('utf-8')) > _MAX_PASSWORD_BYTES:
        raise ValueError('密码至少8个字符，且UTF-8编码不超过1024字节')
    return value


class UserCreate(BaseModel):
    invitation_code: str = Field("", max_length=128)
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(max_length=1024)

    _password_policy = field_validator('password')(_validate_new_password)

    @field_validator('username')
    @classmethod
    def nonblank_username(cls, value):
        if not value.strip():
            raise ValueError('用户名不能为空')
        return value
    email: Optional[EmailStr] = None
    role: str = "user"


class UserResponse(BaseModel):
    id: str
    username: str
    email: Optional[str] = None
    phone: Optional[str] = None
    role: str
    avatar: Optional[str] = None
    region: Optional[str] = None
    crops: list = []
    phone_verified: bool = False
    can_use_functions: bool = False
    login_method: Optional[str] = None
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str


class PasswordChange(BaseModel):
    old_password: str
    new_password: str = Field(max_length=1024)

    _password_policy = field_validator('new_password')(_validate_new_password)


class SettingsUpdate(BaseModel):
    settings: dict


class UserUpdate(BaseModel):
    avatar: Optional[str] = None
    region: Optional[str] = None
    crops: Optional[list] = None


class WxLoginRequest(BaseModel):
    code: str = Field(min_length=1, max_length=512)
    nickname: Optional[str] = Field(None, max_length=100)
    avatar: Optional[str] = Field(None, max_length=500)


class WxBindRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(max_length=1024)


class WxConfigResponse(BaseModel):
    appid: str
    enabled: bool


def verify_password(plain_password: str, hashed_password: str) -> bool:
    raw = plain_password.encode('utf-8')
    if not raw or len(raw) > _MAX_PASSWORD_BYTES:
        return False
    try:
        if hashed_password.startswith('pbkdf2_sha256$'):
            scheme, rounds, salt, expected = hashed_password.split('$')
            if int(rounds) != _PASSWORD_ROUNDS:
                return False
            actual = hashlib.pbkdf2_hmac('sha256', raw, base64.b64decode(salt, validate=True), int(rounds))
            return hmac.compare_digest(actual, base64.b64decode(expected, validate=True))
        # Legacy bcrypt hashes cannot distinguish suffixes after byte 72.
        if len(raw) > 72 or not hashed_password.startswith(('$2a$', '$2b$', '$2y$')):
            return False
        return bcrypt.checkpw(raw, hashed_password.encode('utf-8'))
    except (ValueError, TypeError):
        return False


def get_password_hash(password: str) -> str:
    raw = password.encode('utf-8')
    if not raw or len(raw) > _MAX_PASSWORD_BYTES:
        raise ValueError('密码编码长度无效')
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', raw, salt, _PASSWORD_ROUNDS)
    return 'pbkdf2_sha256$' + str(_PASSWORD_ROUNDS) + '$' + base64.b64encode(salt).decode() + '$' + base64.b64encode(digest).decode()


# Precomputed once; an unknown user still performs a full password verification.
_DUMMY_PASSWORD_HASH = get_password_hash('non-user-dummy-password-9a7e0b64')


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=15)
    to_encode.update({"exp": expire, "jti": secrets.token_hex(16)})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def user_access_token(user, expires_delta, login_method="password"):
    return create_access_token({"sub": user.id, "ver": user.auth_version or 0,
                                "kind": "access", "login_method": login_method}, expires_delta)


def _user_from_token(token, storage):
    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    if storage.db.get(RevokedToken, hashlib.sha256(token.encode()).hexdigest()) is not None:
        return None
    # 旧版按用户名签发的令牌不再接受，避免用户名被复用后继承身份。
    if payload.get("kind") != "access" or not isinstance(payload.get("sub"), str):
        return None
    version = payload.get("ver")
    method = payload.get("login_method")
    if type(version) is not int or method not in ("password", "wechat", "sms"):
        return None
    user = storage.get_user_by_id(payload["sub"])
    return (user, method) if user and user.auth_version == version else None


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)]
) -> dict:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        identity = await run_in_threadpool(_user_from_token, token, StorageService(db))
    except JWTError:
        raise credentials_exception

    if identity is None:
        raise credentials_exception
    user, login_method = identity
    return {
        "login_method": login_method,
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "email": user.email,
        "phone": user.phone,
        "avatar": user.avatar,
        "region": user.region,
        "crops": user.crops or [],
        "phone_verified": bool(user.phone),
        "can_use_functions": login_method == "password" or bool(user.phone),
    }


async def get_current_active_user(
    current_user: Annotated[dict, Depends(get_current_user)],
    request: Request = None,
) -> dict:
    if request is not None and request.url.path.endswith("/export") and request.scope.get("acquire_inference"):
        request.scope["acquire_inference"]()
    return current_user


async def get_optional_user(
    token: Annotated[Optional[str], Depends(oauth2_scheme_optional)],
    db: Annotated[Session, Depends(get_db)]
) -> Optional[dict]:
    """可选登录态：无 token 或 token 失效时返回 None，不抛异常。"""
    if not token:
        return None
    try:
        identity = await run_in_threadpool(_user_from_token, token, StorageService(db))
    except JWTError:
        return None
    if identity is None:
        return None
    user, login_method = identity
    return {
        "login_method": login_method,
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "phone": user.phone,
        "phone_verified": bool(user.phone),
        "can_use_functions": login_method == "password" or bool(user.phone),
    }


async def require_phone_verified(
    current_user: Annotated[dict, Depends(get_current_active_user)],
    request: Request = None,
) -> dict:
    """网页账号密码登录无需手机号；微信/SMS登录保留原手机号策略。"""
    if current_user.get("login_method") != "password" and not current_user.get("phone_verified"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="请先完成手机号验证后使用此功能",
        )
    if request is not None and request.scope.get("acquire_inference"):
        request.scope["acquire_inference"]()
    return current_user


def require_role(allowed_roles: list):
    async def role_checker(current_user: Annotated[dict, Depends(get_current_active_user)], request: Request = None):
        if current_user["role"] not in allowed_roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        if request is not None and request.scope.get("acquire_inference"):
            request.scope["acquire_inference"]()
        return current_user
    return role_checker


def _to_user_response(user, login_method=None) -> UserResponse:
    return UserResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        phone=user.phone,
        role=user.role,
        avatar=user.avatar,
        region=user.region,
        crops=user.crops or [],
        phone_verified=bool(user.phone),
        created_at=user.created_at,
        login_method=login_method,
        can_use_functions=login_method == "password" or bool(user.phone),
    )


class InvitationRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    email: Optional[EmailStr] = None

    @field_validator('username')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('用户名不能为空')
        return value


@router.post('/registration-invitations', dependencies=[Depends(require_role(['admin']))])
def issue_registration_invitation(request: InvitationRequest, db: Annotated[Session, Depends(get_db)],
                                  http_request: Request = None):
    auth_budget(db, 'issue-invitation', _client_ip(http_request), request.username)
    storage = StorageService(db)
    if storage.get_user_by_username(request.username) or (request.email and storage.get_user_by_email(str(request.email))):
        raise HTTPException(status_code=409, detail='该注册信息已被使用')
    code = secrets.token_urlsafe(32)
    expiry = datetime.utcnow() + timedelta(hours=24)
    db.add(RegistrationInvitation(digest=digest('registration:' + code), username=request.username,
        email=str(request.email).casefold() if request.email else None, expires_at=expiry))
    db.commit()
    return {'invitation_code':code, 'username':request.username, 'email':request.email, 'expires_at':expiry}


@router.post("/register", response_model=UserResponse)
def register(user: UserCreate, db: Annotated[Session, Depends(get_db)], http_request: Request = None):
    auth_budget(db, 'register', _client_ip(http_request), user.username)
    # Do equal password work for all valid-shaped requests, before any account lookup.
    hashed = get_password_hash(user.password)
    email = str(user.email).casefold() if user.email else None
    try:
        invitation = db.query(RegistrationInvitation).filter(
            RegistrationInvitation.digest == digest('registration:' + user.invitation_code),
            RegistrationInvitation.username == user.username, RegistrationInvitation.email == email,
            RegistrationInvitation.expires_at > datetime.utcnow(), RegistrationInvitation.consumed_at.is_(None))
        if invitation.update({RegistrationInvitation.consumed_at: datetime.utcnow()}, synchronize_session=False) != 1:
            db.rollback()
            raise HTTPException(status_code=400, detail='无法完成注册，请核对管理员提供的注册信息与邀请码')
        import uuid
        new_user = User(id=str(uuid.uuid4()), username=user.username, password_hash=hashed, email=email, role='user')
        db.add(new_user)
        db.flush()
        response = _to_user_response(new_user)
        db.commit()
        return response
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail='无法完成注册，请核对管理员提供的注册信息与邀请码') from exc
    except Exception:
        db.rollback()
        raise


@router.post("/login", response_model=Token)
def login(form_data: Annotated[OAuth2PasswordRequestForm, Depends()], http_request: Request,
          db: Annotated[Session, Depends(get_db)]):
    ip = _client_ip(http_request)
    auth_budget(db, 'login', ip, form_data.username)
    _assert_login_allowed(db, form_data.username, ip)
    # Serialize credential verification/signing with password changes and admin resets.
    user = db.query(User).filter(User.username == form_data.username).populate_existing().with_for_update().first()
    valid = verify_password(form_data.password, user.password_hash if user else _DUMMY_PASSWORD_HASH)
    if not user or not valid:
        _record_login_failure(db, form_data.username, ip)
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    if user.password_hash.startswith(('$2a$', '$2b$', '$2y$')):
        user.password_hash = get_password_hash(form_data.password)
    db.query(AuthBudget).filter(AuthBudget.key == _failure_key(form_data.username, ip)).delete(synchronize_session=False)
    token = user_access_token(user, timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    db.commit()
    return {"access_token": token, "token_type": "bearer"}


@router.post("/logout")
def logout(token: Annotated[str, Depends(oauth2_scheme)],
           current_user: Annotated[dict, Depends(get_current_active_user)],
           db: Annotated[Session, Depends(get_db)]):
    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    insert_once(db, RevokedToken, {'digest': hashlib.sha256(token.encode()).hexdigest(),
        'expires_at': datetime.utcfromtimestamp(payload['exp'])})
    db.query(RevokedToken).filter(RevokedToken.expires_at < datetime.utcnow()).delete(synchronize_session=False)
    db.commit()
    return {"success": True}


@router.get("/wx-config", response_model=WxConfigResponse)
def wx_config():
    return {"appid": settings.WX_APPID, "enabled": bool(settings.WX_APPID and settings.WX_SECRET)}


# ---------- 手机号验证码 ----------
_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")


class SendCodeRequest(BaseModel):
    phone: str = Field(max_length=20)


class VerifyCodeRequest(BaseModel):
    phone: str = Field(max_length=20)
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


def _validate_phone(phone: str) -> None:
    if not _PHONE_RE.match(phone or ""):
        raise HTTPException(status_code=400, detail="手机号格式不正确")


def _gen_code() -> str:
    return f"{secrets.randbelow(1000000):06d}"


async def _send_sms(phone: str, code: str) -> bool:
    """发送网关短信；本机开发模式需由调用方额外验证，不记录明文验证码。"""
    if settings.SMS_API_URL and settings.SMS_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    settings.SMS_API_URL,
                    headers={"Authorization": f"Bearer {settings.SMS_API_KEY}"},
                    json={"phone": phone, "code": code, "sign": settings.SMS_SIGN_NAME},
                )
                ok = resp.status_code < 300
                if not ok:
                    logger.error("SMS gateway error: status=%s", resp.status_code)
                return ok
        except Exception:  # noqa: BLE001
            logger.error("SMS gateway request failed")
            return False
    # Development code is returned only to an explicitly enabled loopback caller.
    if settings.APP_ENV != "development" or not settings.SMS_DEV_MODE:
        return False
    logger.info("Development SMS generated (code omitted)")
    return True


@router.post("/send-code")
async def send_sms_code(request: SendCodeRequest, http_request: Request,
                        db: Annotated[Session, Depends(get_db)]):
    _validate_phone(request.phone)
    gateway = bool(settings.SMS_API_URL and settings.SMS_API_KEY)
    import ipaddress
    try:
        local = ipaddress.ip_address(_client_ip(http_request)).is_loopback
    except ValueError:
        local = False
    dev = settings.APP_ENV == 'development' and settings.SMS_DEV_MODE and local
    if settings.SMS_DEV_MODE and settings.APP_ENV != 'development':
        raise HTTPException(status_code=503, detail="生产环境禁止开发短信")
    if not gateway and not dev:
        raise HTTPException(status_code=503, detail="短信服务未配置，暂不可使用验证码登录或绑定")
    await run_in_threadpool(auth_budget, db, 'send-code', _client_ip(http_request), request.phone)
    await run_in_threadpool(consume_budgets, db, [('sms-day-ip:' + _client_ip(http_request), 10, 86400)])
    code = _gen_code()
    key, delivery = await run_in_threadpool(reserve_sms, db, request.phone, code)
    sent = await _send_sms(request.phone, code)
    if not sent:
        db.query(SmsChallenge).filter(SmsChallenge.key == key,
            SmsChallenge.delivery_token == delivery).delete(synchronize_session=False)
        db.commit()
        raise HTTPException(status_code=502, detail="验证码发送失败，请稍后重试")
    return {"success": True, "message": "验证码已发送", **({'dev_code': code} if dev and not gateway else {})}


@router.post("/verify-code")
def verify_sms_code(request: VerifyCodeRequest, db: Annotated[Session, Depends(get_db)],
                    current_user: Annotated[Optional[dict], Depends(get_optional_user)] = None,
                    http_request: Request = None):
    _validate_phone(request.phone)
    auth_budget(db, 'verify-code', _client_ip(http_request), request.phone)
    consume_sms(db, request.phone, request.code)
    try:
        storage = StorageService(db)
        user = storage.get_user_by_phone(request.phone)
        if current_user:
            user = db.query(User).filter(User.id == current_user['id']).with_for_update().first()
            if not user:
                raise HTTPException(status_code=401, detail="账号不存在")
            if user.phone and user.phone != request.phone:
                raise HTTPException(status_code=409, detail="当前账号已绑定其他手机号")
            owner = storage.get_user_by_phone(request.phone)
            if owner and owner.id != user.id:
                raise HTTPException(status_code=409, detail="该手机号已绑定其他账号")
            user.phone = request.phone
        elif not user:
            import uuid
            user = User(id=str(uuid.uuid4()), username='phone_' + secrets.token_hex(8),
                        password_hash=get_password_hash(secrets.token_urlsafe(24)), role='user', phone=request.phone)
            db.add(user)
        db.flush()
        response = {'access_token': user_access_token(user, timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES), login_method='sms'),
                    'token_type':'bearer', 'user':_to_user_response(user, 'sms')}
        db.commit()
        return response
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="手机号绑定状态已变化，请重试") from exc
    except Exception:
        db.rollback()
        raise


def _finish_wx_login(db, openid, password_hash, avatar):
    """Runs entirely in a worker thread; user and openid are one atomic insert."""
    import uuid
    user = db.query(User).filter(User.wechat_openid == openid).first()
    created = False
    if user is None:
        user = User(id=str(uuid.uuid4()), username='wx_' + secrets.token_hex(8),
                    password_hash=password_hash, role='user', wechat_openid=openid, avatar=avatar)
        db.add(user)
        try:
            db.commit()
            created = True
        except IntegrityError:
            db.rollback()
            user = db.query(User).filter(User.wechat_openid == openid).first()
            if user is None:
                raise HTTPException(status_code=409, detail='微信账号创建冲突，请重试')
    db.refresh(user)
    return {'access_token': user_access_token(user, timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES), 'wechat'),
            'token_type':'bearer', 'is_new_user':created, 'user':_to_user_response(user, 'wechat')}


@router.post("/wx-login")
async def wx_login(request: WxLoginRequest, db: Annotated[Session, Depends(get_db)], http_request: Request = None):
    await run_in_threadpool(auth_budget, db, 'wx-login', _client_ip(http_request))
    if not settings.WX_APPID or not settings.WX_SECRET:
        raise HTTPException(status_code=503, detail="微信登录未配置")
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get('https://api.weixin.qq.com/sns/jscode2session', params={
            'appid':settings.WX_APPID, 'secret':settings.WX_SECRET, 'js_code':request.code, 'grant_type':'authorization_code'})
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data.get('openid'), str) or not data['openid']:
        raise HTTPException(status_code=401, detail='微信登录失败')
    # Hashing and all synchronous DB operations run outside the event loop.
    hashed = await run_in_threadpool(get_password_hash, secrets.token_urlsafe(24))
    return await run_in_threadpool(_finish_wx_login, db, data['openid'], hashed, request.avatar)


@router.post("/wx-bind", response_model=UserResponse)
def wx_bind_account(
    request: WxBindRequest,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    http_request: Request = None,
):
    """验证发起方微信身份后，共用密码登录频控校验目标密码。"""
    storage = StorageService(db)
    current = storage.get_user_by_id(current_user['id'])
    if not current or not current.wechat_openid:
        raise HTTPException(status_code=403, detail="当前账号没有可绑定的微信身份")
    client_ip = http_request.client.host if http_request and http_request.client else 'unknown'
    auth_budget(db, 'wx-bind', client_ip, request.username)
    _assert_login_allowed(db, request.username, client_ip)
    target = storage.get_user_by_username(request.username)
    if not verify_password(request.password, target.password_hash if target else _DUMMY_PASSWORD_HASH) or not target:
        _record_login_failure(db, request.username, client_ip)
        raise HTTPException(status_code=401, detail="账号或密码错误")

    if current.id == target.id:
        return _to_user_response(target)
    if target.wechat_openid and target.wechat_openid != current.wechat_openid:
        raise HTTPException(status_code=409, detail="目标账号已关联微信")
    # 将微信 openid 转移给目标用户
    openid = current.wechat_openid
    try:
        current.wechat_openid = None
        db.query(User).filter(User.id == current.id).update({User.auth_version: User.auth_version + 1}, synchronize_session=False)
        db.flush()  # 先释放唯一值，两个更新仍处于同一事务。
        target.wechat_openid = openid
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="微信身份关联冲突，请重新登录后再试") from exc
    db.refresh(target)
    return _to_user_response(target)


@router.get("/me", response_model=UserResponse)
def read_users_me(current_user: Annotated[dict, Depends(get_current_active_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    user = storage.get_user_by_id(current_user["id"])
    return _to_user_response(user, current_user.get("login_method"))


@router.put("/me", response_model=UserResponse)
def update_profile(
    update: UserUpdate,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    user = storage.update_user(current_user["id"], **update.model_dump(exclude_unset=True))
    return _to_user_response(user, current_user.get("login_method"))


@router.put("/password")
def change_password(
    request: PasswordChange,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    http_request: Request = None,
):
    auth_budget(db, 'change-password', _client_ip(http_request), current_user["id"])
    user = db.query(User).filter(User.id == current_user["id"]).populate_existing().with_for_update().first()
    if not user or not verify_password(request.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="原密码错误")

    if len(request.new_password) < 6:
        raise HTTPException(status_code=400, detail="新密码长度至少6位")

    user.password_hash = get_password_hash(request.new_password)
    db.query(User).filter(User.id == user.id).update({User.auth_version: User.auth_version + 1}, synchronize_session=False)
    db.commit()
    return {"success": True, "message": "密码修改成功"}


@router.get("/settings")
def get_settings(
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    user_settings = storage.get_user_settings(current_user["id"])
    return {"success": True, "settings": user_settings}


@router.put("/settings")
def update_settings(
    request: SettingsUpdate,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    # Memory has its own validated API; saving an older preferences page must
    # neither enable it nor overwrite or resurrect a user's cleared memory.
    db.query(User).filter(User.id == current_user['id']).update({User.id: User.id}, synchronize_session=False)
    existing = storage.get_user_settings(current_user['id']) or {}
    values = {key: value for key, value in request.settings.items() if key != 'learning_memory'}
    if 'learning_memory' in existing:
        values['learning_memory'] = existing['learning_memory']
    storage.update_user_settings(current_user["id"], values)
    return {"success": True, "message": "设置已保存"}


class RoleUpdate(BaseModel):
    role: str
    region: Optional[str] = None


class ResetPassword(BaseModel):
    new_password: str = Field(max_length=1024)

    _password_policy = field_validator('new_password')(_validate_new_password)


@router.delete("/delete/{username}", dependencies=[Depends(require_role(["admin"]))])
def delete_user(username: str, db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    try:
        success = storage.delete_user(username)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="账号仍有关联业务记录，请先处理关联记录或联系管理员") from exc
    if success:
        return {"message": f"User {username} deleted successfully"}
    else:
        raise HTTPException(status_code=404, detail="User not found")


# Admin endpoints
@router.get("/users", dependencies=[Depends(require_role(["admin"]))])
def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    keyword: Optional[str] = Query(None, max_length=100),
    role: Optional[str] = Query(None),
    db: Annotated[Session, Depends(get_db)] = None
):
    storage = StorageService(db)
    users = storage.get_users(skip=skip, limit=limit, keyword=keyword, role=role)
    return [_to_user_response(u) for u in users]


@router.put("/users/{user_id}/role", dependencies=[Depends(require_role(["admin"]))])
def update_user_role(
    user_id: str,
    request: RoleUpdate,
    db: Annotated[Session, Depends(get_db)]
):
    if request.role not in ("user", "expert", "admin"):
        raise HTTPException(status_code=400, detail="无效的角色")
    storage = StorageService(db)
    updates = {"role": request.role}
    if request.region is not None:
        updates["region"] = request.region
    user = storage.update_user(user_id, **updates)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {"success": True, "message": "Role updated"}


@router.put("/users/{user_id}/password", dependencies=[Depends(require_role(["admin"]))])
def reset_user_password(
    user_id: str,
    request: ResetPassword,
    db: Annotated[Session, Depends(get_db)],
    http_request: Request = None,
):
    auth_budget(db, 'reset-password', _client_ip(http_request), user_id)
    if len(request.new_password) < 6:
        raise HTTPException(status_code=400, detail="新密码长度至少6位")
    storage = StorageService(db)
    user = storage.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    db.query(User).filter(User.id == user_id).update({User.password_hash: get_password_hash(request.new_password),
        User.auth_version: User.auth_version + 1}, synchronize_session=False)
    db.commit()
    db.expire_all()
    return {"success": True, "message": "密码已重置"}
