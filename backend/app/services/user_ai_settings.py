"""
Per-user "Bring Your Own AI API Key" (see also
app/services/encryption.py). Lets an individual user store their own AI
provider API key so their own AI-touching requests use it instead of the
server-managed key configured in app/config.py — without a second AI
implementation. This module never talks to a provider itself; it only
stores/retrieves an encrypted key and hands the decrypted key to
app/ai/orchestrator.py, which supplies it as a per-request override into
the existing provider abstraction (app/ai/providers/).

Security invariants this module exists to guarantee:
  - The plaintext key is never persisted (only Fernet ciphertext is stored).
  - The plaintext key is never returned from get_status() — only a masked
    representation computed on the fly.
  - Every read/write is scoped to a single user_id, resolved server-side
    from the authenticated user (see app/routers/user_ai_settings.py) —
    callers here never accept a user_id from client-supplied request data,
    which is what actually prevents IDOR, not anything in this file itself.
  - get_decrypted_key() is the only function that returns real key
    material, and it's documented as server-side-only.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.models import UserAISetting
from app.services.encryption import decrypt_secret, encrypt_secret

SUPPORTED_PROVIDERS = ("claude", "openai", "gemini")
MIN_KEY_LENGTH = 8


def _mask(api_key: str) -> str:
    """Never logged, never persisted — computed only for a single response."""
    if len(api_key) <= 8:
        return "*" * len(api_key)
    return f"{api_key[:6]}{'*' * 4}{api_key[-4:]}"


def get_status(db: Session, user_id: str) -> dict:
    """Safe, client-facing status — never includes the real key."""
    row = db.query(UserAISetting).filter(UserAISetting.user_id == user_id).first()
    if row is None:
        return {"configured": False, "provider": None, "masked_key": None}

    plaintext = decrypt_secret(row.encrypted_api_key)
    # A decrypt failure here (e.g. the encryption secret was rotated since
    # this row was written) must never surface as a 500 or as the raw
    # ciphertext — report it as configured-but-unmaskable rather than
    # leaking internal state or crashing the settings page.
    masked_key = _mask(plaintext) if plaintext else "(unavailable)"
    return {"configured": True, "provider": row.provider, "masked_key": masked_key}


def save_key(db: Session, user_id: str, provider: str, api_key: str) -> dict:
    provider = (provider or "").strip().lower()
    api_key = (api_key or "").strip()

    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"provider must be one of: {', '.join(SUPPORTED_PROVIDERS)}")
    if len(api_key) < MIN_KEY_LENGTH:
        raise ValueError("api_key is required and must be a plausible key")

    encrypted = encrypt_secret(api_key)
    row = db.query(UserAISetting).filter(UserAISetting.user_id == user_id).first()
    if row is None:
        row = UserAISetting(user_id=user_id, provider=provider, encrypted_api_key=encrypted)
    else:
        row.provider = provider
        row.encrypted_api_key = encrypted
        row.updated_at = datetime.utcnow()
    db.add(row)
    db.commit()
    return get_status(db, user_id)


def delete_key(db: Session, user_id: str) -> bool:
    """Returns True if a key existed and was removed, False if there was
    nothing to delete (both are a valid, non-error outcome for DELETE)."""
    deleted = db.query(UserAISetting).filter(UserAISetting.user_id == user_id).delete()
    db.commit()
    return bool(deleted)


def get_decrypted_key(db: Session, user_id: str | None) -> tuple[str, str] | None:
    """Server-side only. Returns (provider, plaintext_api_key), or None if
    the user has no personal key configured or it can't be decrypted.
    Callers (app/ai/orchestrator.py) must use this value only to make a
    provider request on the user's behalf — never log it, never include it
    in any persisted record (AuditLog, AIResponseRecord, etc.), and never
    return it in an API response."""
    if not user_id:
        return None
    row = db.query(UserAISetting).filter(UserAISetting.user_id == user_id).first()
    if row is None:
        return None
    plaintext = decrypt_secret(row.encrypted_api_key)
    if not plaintext:
        return None
    return row.provider, plaintext
