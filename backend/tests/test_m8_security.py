from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.config import settings
from app.security import create_access_token, create_refresh_token, decode_token
from app.main import validate_production_configuration


def test_jwt_uses_explicit_issuer_audience_and_type_claims():
    token = create_access_token("m8-user", "user", "org-1")
    claims = decode_token(token)
    assert claims["iss"] == settings.jwt_issuer
    assert claims["aud"] == settings.jwt_audience
    assert claims["type"] == "access"
    assert claims["org"] == "org-1"


def test_refresh_token_is_not_access_token():
    token = create_refresh_token("m8-user", "user", "org-1")
    assert decode_token(token)["type"] == "refresh"


def test_jwt_rejects_wrong_audience_and_issuer():
    payload = {"sub": "u", "role": "user", "type": "access",
               "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
               "iss": "wrong", "aud": "wrong"}
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS256")
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(token)


def test_jwt_rejects_unsupported_algorithm():
    payload = {"sub": "u", "role": "user", "type": "access",
               "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
               "iss": settings.jwt_issuer, "aud": settings.jwt_audience}
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS384")
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(token)


def test_production_rejects_default_secrets_and_missing_redis():
    class Config:
        environment = "production"
        jwt_secret = "CHANGE_ME_INSECURE_DEV_SECRET"
        ai_key_encryption_secret = "CHANGE_ME_INSECURE_ENCRYPTION_SECRET"
        jwt_algorithm = "HS256"
        rate_limit_storage_url = ""
        initial_admin_password = "changeme123"
        workflow_scheduler_enabled = False
        infrastructure_sync_enabled = False
    with pytest.raises(RuntimeError):
        validate_production_configuration(Config())


def test_production_accepts_only_explicit_secure_config():
    class Config:
        environment = "production"
        jwt_secret = "a" * 64
        ai_key_encryption_secret = "b" * 64
        jwt_algorithm = "HS256"
        rate_limit_storage_url = "rediss://redis.example:6379/0"
        initial_admin_password = ""
        workflow_scheduler_enabled = False
        infrastructure_sync_enabled = False
    validate_production_configuration(Config())


def test_jwt_rejects_expired_token():
    payload = {"sub": "u", "role": "user", "type": "access",
               "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
               "iss": settings.jwt_issuer, "aud": settings.jwt_audience}
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS256")
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(token)


def test_jwt_rejects_invalid_signature():
    token = jwt.encode({"sub": "u", "role": "user", "type": "access",
                        "exp": datetime.now(timezone.utc) + timedelta(minutes=1),
                        "iss": settings.jwt_issuer, "aud": settings.jwt_audience},
                       "different-secret".ljust(40, "x"), algorithm="HS256")
    with pytest.raises(jwt.InvalidSignatureError):
        decode_token(token)


def test_production_rejects_long_template_placeholder_secrets():
    class Config:
        environment = "production"
        jwt_secret = "REPLACE_WITH_RANDOM_64_CHARACTER_SECRET"
        ai_key_encryption_secret = "b" * 64
        jwt_algorithm = "HS256"
        rate_limit_storage_url = "rediss://redis.example:6379/0"
        initial_admin_password = ""
        workflow_scheduler_enabled = False
        infrastructure_sync_enabled = False
    with pytest.raises(RuntimeError, match="template placeholders"):
        validate_production_configuration(Config())
