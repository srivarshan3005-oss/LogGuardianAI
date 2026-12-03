"""Identity-aware rate limiting with optional shared storage.

When Redis is configured, limits are shared across workers. Without it, the
in-memory backend is development-only and explicitly not globally enforced.
"""
import jwt
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings


def rate_limit_key(request):
    authorization = request.headers.get("Authorization", "")
    if authorization.startswith("Bearer "):
        try:
            claims = jwt.decode(
                authorization[7:], settings.jwt_secret, algorithms=["HS256"],
                issuer=settings.jwt_issuer, audience=settings.jwt_audience,
                options={"require": ["sub", "iss", "aud", "exp"]},
            )
            subject = claims.get("sub")
            organization = claims.get("org")
            if subject and organization:
                return f"org:{organization}:user:{subject}"
            if subject:
                return f"user:{subject}"
        except jwt.InvalidTokenError:
            pass
    return f"ip:{get_remote_address(request)}"


_storage = settings.rate_limit_storage_url or "memory://"
limiter = Limiter(
    key_func=rate_limit_key,
    enabled=settings.rate_limit_enabled,
    storage_uri=_storage,
)
