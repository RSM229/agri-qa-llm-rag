"""Shared authentication state. Every reservation/consumption is a DB transaction."""
import hashlib
import hmac
import time
import uuid
from datetime import datetime, timedelta
from fastapi import HTTPException
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from app.config import settings
from app.models.db_models import AuthBudget, SmsChallenge


def digest(value):
    return hmac.new(settings.SECRET_KEY.encode(), value.encode(), hashlib.sha256).hexdigest()


def insert_once(db, model, values):
    if db.get_bind().dialect.name == 'mysql':
        key = list(model.__table__.primary_key.columns)[0].name
        statement = mysql_insert(model).values(**values)
        statement = statement.on_duplicate_key_update(**{key: statement.inserted[key]})
    else:
        statement = sqlite_insert(model).values(**values).on_conflict_do_nothing()
    db.execute(statement)


def consume_budgets(db, budgets):
    """Fixed windows; atomic conditional increments prevent over-admission across workers."""
    now = time.time()
    try:
        for label, limit, seconds in budgets:
            window = int(now // seconds) * seconds
            key = digest(label + ':' + str(window))
            expiry = datetime.utcfromtimestamp(window + seconds)
            insert_once(db, AuthBudget, {'key': key, 'hits': 0, 'expires_at': expiry})
            count = db.query(AuthBudget).filter(AuthBudget.key == key, AuthBudget.hits < limit).update(
                {AuthBudget.hits: AuthBudget.hits + 1}, synchronize_session=False)
            if count != 1:
                db.rollback()
                raise HTTPException(status_code=429, detail='认证请求过于频繁，请稍后重试',
                                    headers={'Retry-After': str(max(1, int(window + seconds - now) + 1))})
        db.commit()
    except Exception:
        db.rollback()
        raise


def auth_budget(db, action, ip, identity=''):
    # Bound overall/IP spend as well as per-route and per-account attempts.
    budgets = [('global-auth', 2000, 900), ('global-ip:' + ip, 120, 900), (action + ':ip:' + ip, 30 if action=='register' else 60, 900)]
    if identity:
        normalized = identity.strip().lower()[:254]
        budgets += [(action + ':account:' + normalized, 20, 900),
                    (action + ':pair:' + normalized + ':' + ip, 10, 900)]
    consume_budgets(db, budgets)


def reserve_sms(db, phone, code):
    now = datetime.utcnow()
    key = digest('sms:' + phone)
    token = str(uuid.uuid4())
    try:
        insert_once(db, SmsChallenge, {'key': key, 'code_hash': '', 'delivery_token': token,
            'attempts': 0, 'sent_at': now - timedelta(seconds=61), 'expires_at': now})
        count = db.query(SmsChallenge).filter(SmsChallenge.key == key,
            SmsChallenge.sent_at <= now - timedelta(seconds=60)).update({
                SmsChallenge.code_hash: digest('code:' + phone + ':' + code), SmsChallenge.delivery_token: token,
                SmsChallenge.attempts: 0, SmsChallenge.sent_at: now,
                SmsChallenge.expires_at: now + timedelta(minutes=5)}, synchronize_session=False)
        if count != 1:
            db.rollback()
            raise HTTPException(status_code=429, detail='验证码发送过于频繁', headers={'Retry-After':'60'})
        db.commit()
        return key, token
    except Exception:
        db.rollback()
        raise


def consume_sms(db, phone, code):
    """Consume only in caller's account transaction. Rollback restores a failed binding."""
    key = digest('sms:' + phone)
    now = datetime.utcnow()
    valid = db.query(SmsChallenge).filter(SmsChallenge.key == key,
        SmsChallenge.expires_at > now, SmsChallenge.attempts < 5)
    if valid.filter(SmsChallenge.code_hash == digest('code:' + phone + ':' + code)).delete(synchronize_session=False) == 1:
        return
    # A failed attempt is durable even though the request returns an error.
    valid.update({SmsChallenge.attempts: SmsChallenge.attempts + 1}, synchronize_session=False)
    db.commit()
    raise HTTPException(status_code=400, detail='验证码错误、过期或已使用，请重新获取')
