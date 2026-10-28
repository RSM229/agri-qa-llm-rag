import logging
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
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session
from app.config import settings
from app.database import get_db
from app.services.storage_service import StorageService

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


# ---------- 登录失败频控 ----------
# 短信侧一直有 60s 间隔 + attempts 上限，密码登录却是无限次尝试，可被离线字典撞库。
# 这里按「用户名 + 客户端 IP」滑动窗口计数，超限返回 429 并给 Retry-After。
# 说明：纯内存实现，单进程 uvicorn 下有效；多 worker 部署需换成 Redis。
_LOGIN_MAX_FAILURES = 5
_LOGIN_WINDOW_SECONDS = 15 * 60
_LOGIN_STATE_MAX_KEYS = 2000
_login_failures: dict = {}


def _login_key(username: str, client_ip: str) -> str:
    return f"{(username or '').strip().lower()}|{client_ip}"


def _recent_login_failures(key: str, now: float) -> list:
    """取出窗口内的失败时间戳，顺带清理过期记录。"""
    hits = [t for t in _login_failures.get(key, ()) if now - t < _LOGIN_WINDOW_SECONDS]
    if hits:
        _login_failures[key] = hits
    else:
        _login_failures.pop(key, None)
    return hits


def _prune_login_failures(now: float) -> None:
    for key in [k for k, stamps in _login_failures.items()
                if not stamps or now - stamps[-1] > _LOGIN_WINDOW_SECONDS]:
        _login_failures.pop(key, None)


def _assert_login_allowed(key: str) -> None:
    now = time.time()
    hits = _recent_login_failures(key, now)
    if len(hits) < _LOGIN_MAX_FAILURES:
        return
    wait = max(1, int(_LOGIN_WINDOW_SECONDS - (now - hits[0])) + 1)
    raise HTTPException(
        status_code=429,
        detail=f"登录失败次数过多，请 {wait} 秒后重试",
        headers={"Retry-After": str(wait)},
    )


def _record_login_failure(key: str) -> None:
    now = time.time()
    hits = _recent_login_failures(key, now)
    hits.append(now)
    _login_failures[key] = hits
    if len(_login_failures) > _LOGIN_STATE_MAX_KEYS:
        _prune_login_failures(now)


def _reset_login_failures(key: str) -> None:
    _login_failures.pop(key, None)


class UserCreate(BaseModel):
    username: str
    password: str
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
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
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    username: str | None = None


class PasswordChange(BaseModel):
    old_password: str
    new_password: str


class SettingsUpdate(BaseModel):
    settings: dict


class UserUpdate(BaseModel):
    avatar: Optional[str] = None
    region: Optional[str] = None
    crops: Optional[list] = None


class WxLoginRequest(BaseModel):
    code: str
    nickname: Optional[str] = None
    avatar: Optional[str] = None


class WxBindRequest(BaseModel):
    username: str
    password: str


class WxConfigResponse(BaseModel):
    appid: str
    enabled: bool


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))


def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=15)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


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
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
        token_data = TokenData(username=username)
    except JWTError:
        raise credentials_exception

    storage = StorageService(db)
    user = storage.get_user_by_username(token_data.username)
    if user is None:
        raise credentials_exception
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "email": user.email,
        "phone": user.phone,
        "avatar": user.avatar,
        "region": user.region,
        "crops": user.crops or [],
        "phone_verified": bool(user.phone),
    }


async def get_current_active_user(
    current_user: Annotated[dict, Depends(get_current_user)]
) -> dict:
    return current_user


async def get_optional_user(
    token: Annotated[Optional[str], Depends(oauth2_scheme_optional)],
    db: Annotated[Session, Depends(get_db)]
) -> Optional[dict]:
    """可选登录态：无 token 或 token 失效时返回 None，不抛异常。"""
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        username = payload.get("sub")
        if not username:
            return None
    except JWTError:
        return None
    user = StorageService(db).get_user_by_username(username)
    if user is None:
        return None
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "phone": user.phone,
        "phone_verified": bool(user.phone),
    }


async def require_phone_verified(
    current_user: Annotated[dict, Depends(get_current_active_user)]
) -> dict:
    """核心功能门槛：必须已完成手机号验证码验证。"""
    if not current_user.get("phone_verified"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="请先完成手机号验证后使用此功能",
        )
    return current_user


def require_role(allowed_roles: list):
    async def role_checker(current_user: Annotated[dict, Depends(get_current_active_user)]):
        if current_user["role"] not in allowed_roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return current_user
    return role_checker


def _to_user_response(user) -> UserResponse:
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
    )


@router.post("/register", response_model=UserResponse)
def register(user: UserCreate, db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    existing_user = storage.get_user_by_username(user.username)
    if existing_user:
        raise HTTPException(status_code=400, detail="用户名已被注册")
    if user.email and storage.get_user_by_email(user.email):
        raise HTTPException(status_code=400, detail="邮箱已被注册")
    if user.phone and storage.get_user_by_phone(user.phone):
        raise HTTPException(status_code=400, detail="手机号已被注册")

    password_hash = get_password_hash(user.password)
    # 注册接口不可自行指定管理员角色,统一为普通用户
    new_user = storage.create_user(
        user.username,
        password_hash,
        role="user",
        email=user.email,
        phone=user.phone,
    )

    return _to_user_response(new_user)


@router.post("/login", response_model=Token)
def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    http_request: Request,
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    client_ip = http_request.client.host if http_request.client else "unknown"
    throttle_key = _login_key(form_data.username, client_ip)
    # 先判锁定再验密码：避免把「账号是否存在」通过响应差异暴露给撞库脚本
    _assert_login_allowed(throttle_key)

    user = storage.get_user_by_username(form_data.username)
    if not user or not verify_password(form_data.password, user.password_hash):
        _record_login_failure(throttle_key)
        raise HTTPException(status_code=401, detail="Incorrect username or password")

    _reset_login_failures(throttle_key)
    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(data={"sub": user.username}, expires_delta=access_token_expires)
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/wx-config", response_model=WxConfigResponse)
def wx_config():
    return {"appid": settings.WX_APPID, "enabled": bool(settings.WX_APPID and settings.WX_SECRET)}


# ---------- 手机号验证码 ----------
# 验证码存储：手机号 -> {code, expires_at, attempts, last_sent_at}
_sms_codes: dict = {}
_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
_CODE_TTL_SECONDS = 5 * 60
_SEND_INTERVAL_SECONDS = 60
_MAX_ATTEMPTS = 5


class SendCodeRequest(BaseModel):
    phone: str


class VerifyCodeRequest(BaseModel):
    phone: str
    code: str


def _validate_phone(phone: str) -> None:
    if not _PHONE_RE.match(phone or ""):
        raise HTTPException(status_code=400, detail="手机号格式不正确")


def _gen_code() -> str:
    return f"{secrets.randbelow(1000000):06d}"


async def _send_sms(phone: str, code: str) -> bool:
    """发送短信验证码。未配置 SMS 网关时为开发模式：仅记录日志。"""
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
                    logger.error("SMS gateway error: %s %s", resp.status_code, resp.text[:200])
                return ok
        except Exception as exc:  # noqa: BLE001
            logger.error("SMS gateway exception: %s", exc)
            return False
    # 开发模式（未配置短信网关）：仅记录到日志，便于本地联调。
    # 注意：验证码属敏感信息，只走 logger，不再额外 print 到标准输出。
    logger.info("[DEV SMS] phone=%s code=%s", phone, code)
    return True


@router.post("/send-code")
async def send_sms_code(request: SendCodeRequest, http_request: Request):
    _validate_phone(request.phone)
    phone = request.phone
    now = time.time()

    record = _sms_codes.get(phone)
    if record and now - record["last_sent_at"] < _SEND_INTERVAL_SECONDS:
        wait = int(_SEND_INTERVAL_SECONDS - (now - record["last_sent_at"]))
        raise HTTPException(status_code=429, detail=f"验证码发送过于频繁，请 {wait} 秒后重试")

    client_ip = http_request.client.host if http_request.client else "unknown"
    today = datetime.utcnow().strftime("%Y-%m-%d")
    ip_count = _sms_codes.setdefault("__rate__", {})
    key = f"{client_ip}:{today}"
    if ip_count.get(key, 0) >= 10:
        raise HTTPException(status_code=429, detail="今日发送次数已达上限")
    ip_count[key] = ip_count.get(key, 0) + 1

    code = _gen_code() if (settings.SMS_API_URL and settings.SMS_API_KEY) else "123456"
    _sms_codes[phone] = {
        "code": code,
        "expires_at": now + _CODE_TTL_SECONDS,
        "attempts": 0,
        "last_sent_at": now,
    }

    sent = await _send_sms(phone, code)
    if not sent:
        _sms_codes.pop(phone, None)
        raise HTTPException(status_code=502, detail="验证码发送失败，请稍后重试")

    return {
        "success": True,
        "message": "验证码已发送",
        "dev_code": code if not (settings.SMS_API_URL and settings.SMS_API_KEY) else None,
    }


@router.post("/verify-code")
def verify_sms_code(
    request: VerifyCodeRequest,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[Optional[dict], Depends(get_optional_user)] = None,
):
    _validate_phone(request.phone)
    phone = request.phone
    now = time.time()

    record = _sms_codes.get(phone)
    if not record or now > record["expires_at"]:
        raise HTTPException(status_code=400, detail="验证码已过期，请重新获取")
    if record["attempts"] >= _MAX_ATTEMPTS:
        _sms_codes.pop(phone, None)
        raise HTTPException(status_code=400, detail="验证码错误次数过多，请重新获取")
    if request.code != record["code"]:
        record["attempts"] += 1
        raise HTTPException(status_code=400, detail="验证码错误")

    # 验证通过：绑定手机号
    storage = StorageService(db)
    user = storage.get_user_by_phone(phone)

    if current_user:
        # 已登录用户（如微信登录）：把手机号绑定到当前账号，保留现有会话
        user = storage.get_user_by_id(current_user["id"])
        if user.phone and user.phone != phone:
            raise HTTPException(status_code=409, detail="当前账号已绑定其他手机号")
        if storage.get_user_by_phone(phone) and storage.get_user_by_phone(phone).id != user.id:
            raise HTTPException(status_code=409, detail="该手机号已绑定其他账号")
        user.phone = phone
        db.commit()
        db.refresh(user)
    else:
        # 未登录：按手机号查找或创建账号
        if user and not user.wechat_openid:
            raise HTTPException(status_code=409, detail="该手机号已绑定其他账号")
        if not user:
            username = f"phone_{phone[-8:]}"
            if storage.get_user_by_username(username):
                username = f"phone_{secrets.token_hex(4)}"
            user = storage.create_user(
                username=username,
                password_hash=get_password_hash(secrets.token_urlsafe(16)),
                role="user",
                phone=phone,
            )

    _sms_codes.pop(phone, None)

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.username}, expires_delta=access_token_expires
    )
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": _to_user_response(user),
    }


@router.post("/wx-login")
async def wx_login(request: WxLoginRequest, db: Annotated[Session, Depends(get_db)]):
    """微信小程序登录：code2session 换取 openid，查找或创建用户。"""
    if not settings.WX_APPID or not settings.WX_SECRET:
        raise HTTPException(status_code=500, detail="微信登录未配置")

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(
            "https://api.weixin.qq.com/sns/jscode2session",
            params={
                "appid": settings.WX_APPID,
                "secret": settings.WX_SECRET,
                "js_code": request.code,
                "grant_type": "authorization_code",
            },
        )
        data = resp.json()

    if "openid" not in data:
        detail = data.get("errmsg", "微信登录失败")
        raise HTTPException(status_code=401, detail=f"微信登录失败: {detail}")

    openid = data["openid"]
    session_key = data.get("session_key", "")

    storage = StorageService(db)
    user = storage.get_user_by_wechat_openid(openid)
    if not user:
        # 首次登录：创建用户
        import uuid
        import secrets
        username = f"wx_{secrets.token_hex(8)}"
        random_password = secrets.token_urlsafe(16)
        password_hash = get_password_hash(random_password)
        user = storage.create_user(
            username=username,
            password_hash=password_hash,
            role="user",
        )
        user.wechat_openid = openid
        if request.nickname:
            user.email = f"{username}@wechat.local"
        if request.avatar:
            user.avatar = request.avatar
        db.commit()
        db.refresh(user)

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(data={"sub": user.username}, expires_delta=access_token_expires)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "is_new_user": user.wechat_openid == openid and (datetime.utcnow() - user.created_at).total_seconds() < 60,
        "user": _to_user_response(user),
    }


@router.post("/wx-bind", response_model=UserResponse)
def wx_bind_account(
    request: WxBindRequest,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    """将当前微信用户与已有账户绑定。"""
    storage = StorageService(db)
    target = storage.get_user_by_username(request.username)
    if not target or not verify_password(request.password, target.password_hash):
        raise HTTPException(status_code=401, detail="账号或密码错误")
    current = storage.get_user_by_id(current_user["id"])
    if not current:
        raise HTTPException(status_code=404, detail="用户不存在")
    # 将微信 openid 转移给目标用户
    target.wechat_openid = current.wechat_openid
    db.commit()
    db.refresh(target)
    return _to_user_response(target)


@router.get("/me", response_model=UserResponse)
def read_users_me(current_user: Annotated[dict, Depends(get_current_active_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    user = storage.get_user_by_id(current_user["id"])
    return _to_user_response(user)


@router.put("/me", response_model=UserResponse)
def update_profile(
    update: UserUpdate,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    user = storage.update_user(current_user["id"], **update.model_dump(exclude_unset=True))
    return _to_user_response(user)


@router.put("/password")
def change_password(
    request: PasswordChange,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    user = storage.get_user_by_id(current_user["id"])
    if not user or not verify_password(request.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="原密码错误")

    if len(request.new_password) < 6:
        raise HTTPException(status_code=400, detail="新密码长度至少6位")

    user.password_hash = get_password_hash(request.new_password)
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
    storage.update_user_settings(current_user["id"], request.settings)
    return {"success": True, "message": "设置已保存"}


class RoleUpdate(BaseModel):
    role: str
    region: Optional[str] = None


class ResetPassword(BaseModel):
    new_password: str


@router.delete("/delete/{username}", dependencies=[Depends(require_role(["admin"]))])
def delete_user(username: str, db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)
    success = storage.delete_user(username)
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
    db: Annotated[Session, Depends(get_db)]
):
    if len(request.new_password) < 6:
        raise HTTPException(status_code=400, detail="新密码长度至少6位")
    storage = StorageService(db)
    user = storage.update_user(user_id, password_hash=get_password_hash(request.new_password))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {"success": True, "message": "密码已重置"}
