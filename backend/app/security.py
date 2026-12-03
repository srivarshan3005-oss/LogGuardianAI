from datetime import datetime, timedelta, timezone
import logging
import re
import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
import jwt
from jwt import InvalidTokenError as JWTError
from passlib.context import CryptContext

from app.config import settings
from app.database import get_db

logger = logging.getLogger("logguardian.security")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

REFRESH_TOKEN_EXPIRE_DAYS = 7
RESET_TOKEN_EXPIRE_MINUTES = 30


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    return pwd_context.verify(plain_password, password_hash)


def validate_password_strength(password: str) -> str | None:
    """Returns an error message if the password is too weak, else None."""
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if not re.search(r"[a-z]", password):
        return "Password must include at least one lowercase letter."
    if not re.search(r"[A-Z]", password):
        return "Password must include at least one uppercase letter."
    if not re.search(r"\d", password):
        return "Password must include at least one number."
    return None


def generate_reset_token() -> tuple[str, str, datetime]:
    """Returns (raw_token_for_the_user, hash_to_store, expiry). The raw token
    is only ever handed to the user (via the mocked 'email'); only its hash
    is persisted, so a leaked database can't be used to reset passwords."""
    raw_token = secrets.token_urlsafe(32)
    token_hash = pwd_context.hash(raw_token)
    expires = datetime.now(timezone.utc) + timedelta(minutes=RESET_TOKEN_EXPIRE_MINUTES)
    return raw_token, token_hash, expires


def create_access_token(subject: str, role: str, organization_id: str | None = None) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {"sub": subject, "role": role, "type": "access", "exp": expire,
               "iss": settings.jwt_issuer, "aud": settings.jwt_audience, "org": organization_id}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def create_refresh_token(subject: str, role: str, organization_id: str | None = None) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    payload = {"sub": subject, "role": role, "type": "refresh", "exp": expire,
               "iss": settings.jwt_issuer, "aud": settings.jwt_audience, "org": organization_id}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(
        token, settings.jwt_secret, algorithms=["HS256"],
        issuer=settings.jwt_issuer, audience=settings.jwt_audience,
        options={"require": ["exp", "iss", "aud", "sub", "type", "role"]},
    )


class CurrentUser:
    def __init__(self, username: str, role: str):
        self.username = username
        self.role = role

    def __str__(self):
        return self.username


def get_current_user(token: str = Depends(oauth2_scheme), db=Depends(get_db)) -> CurrentUser:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            logger.warning("rejected token: wrong token type (%r)", payload.get("type"))
            raise credentials_exception
        username = payload.get("sub")
        if username is None:
            logger.warning("rejected token: no subject claim")
            raise credentials_exception
        # Database role/account state is authoritative. A signed token cannot
        # preserve admin access after a role downgrade or account deletion.
        from app.models import User
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            logger.warning("rejected token: account no longer exists")
            raise credentials_exception
        return CurrentUser(username=user.username, role=user.role)
    except JWTError as exc:
        # Never log the token itself (it's a bearer credential); the
        # exception class name (ExpiredSignatureError, JWTClaimsError, a
        # bad signature, etc.) is enough to distinguish "normal expiry" from
        # "someone is probing with a malformed/forged token" without ever
        # putting credential material in the logs.
        logger.warning("rejected token: %s", type(exc).__name__)
        raise credentials_exception


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.role != "admin":
        logger.warning("admin-required endpoint denied to user %r (role=%r)", user.username, user.role)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required")
    return user


def get_current_user_obj(current: CurrentUser = Depends(get_current_user), db=Depends(get_db)):
    """Resolve the current account row after the DB-backed token check."""
    from app.models import User

    user = db.query(User).filter(User.username == current.username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


def require_admin_obj(user=Depends(get_current_user_obj)):
    """Same admin check as require_admin(), but resolves the full `User` ORM
    row (via get_current_user_obj) instead of the lightweight JWT-derived
    CurrentUser. Needed anywhere an admin-gated endpoint also needs
    `.id` / `.organization_id` — e.g. scoping the audit log to the admin's
    own organization rather than leaking every tenant's data."""
    if user.role != "admin":
        logger.warning("admin-required endpoint denied to user %r (role=%r)", user.username, user.role)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required")
    return user
