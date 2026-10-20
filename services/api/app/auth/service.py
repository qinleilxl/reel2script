import hashlib
import hmac
import secrets
from datetime import timedelta
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from sqlalchemy import select, func
from app.models.tables import User, Session, LoginAttempt, now
from app.config import Settings
from app.errors import AppError
from app.time_utils import as_utc

hasher = PasswordHasher()
# Same work even for unknown identities.
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(32))


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def authenticate(db, token: str | None):
    if not token:
        raise AppError("UNAUTHENTICATED", "请先登录内部试点账户", 401)
    session = db.scalar(select(Session).where(Session.token_hash == digest(token)))
    if not session or as_utc(session.expires_at) <= now():
        raise AppError("UNAUTHENTICATED", "登录已过期，请重新登录", 401)
    user = db.get(User, session.user_id)
    if not user or not user.active:
        raise AppError("UNAUTHENTICATED", "账户不可用", 401)
    return user, session


def login(db, email, password, remote, config: Settings):
    identity = hmac.new(
        config.session_secret.get_secret_value().encode(), remote.encode(), "sha256"
    ).hexdigest()
    attempts = db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.identity_hash == identity, LoginAttempt.created_at > now() - timedelta(minutes=15)
        )
    )
    if attempts >= 10:
        raise AppError("RATE_LIMIT", "登录尝试过多，请 15 分钟后重试", 429)
    user = db.scalar(select(User).where(User.email == email.lower().strip(), User.active.is_(True)))
    try:
        valid = hasher.verify(user.password_hash if user else DUMMY_HASH, password)
    except (VerifyMismatchError, InvalidHashError):
        valid = False
    if not user or not valid:
        db.add(LoginAttempt(identity_hash=identity))
        db.commit()  # failed attempts survive HTTP error rollback
        raise AppError("LOGIN_FAILED", "邮箱或密码不正确", 401)
    token, csrf = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
    session = Session(
        user_id=user.id,
        token_hash=digest(token),
        csrf_token=csrf,
        expires_at=now() + timedelta(seconds=config.session_ttl_seconds),
    )
    db.add(session)
    return token, csrf, user
