"""
Symmetric encryption for secrets-at-rest — currently used only for
user-supplied personal AI provider API keys (see
app/services/user_ai_settings.py). Deliberately separate from password
hashing (app/security.py's bcrypt context, which is one-way): a stored API
key must be recoverable in order to actually call the provider on the
user's behalf, so it's encrypted, not hashed.

Uses Fernet (AES-128-CBC + HMAC-SHA256, from the `cryptography` package),
which is already a transitive dependency here via
`PyJWT` is used for token handling; encryption uses the standard cryptography stack.
added. The encryption key is derived from `settings.ai_key_encryption_secret`
via SHA-256 so operators configure one plain secret string in `.env` (same
ergonomics as JWT_SECRET) rather than needing a pre-generated, correctly
base64-encoded Fernet key.
"""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.ai_key_encryption_secret.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_secret(plaintext: str) -> str:
    """Returns an opaque ciphertext token safe to store in the database."""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str | None:
    """Returns the original plaintext, or None if decryption fails (e.g. the
    encryption secret was rotated, or the stored value is corrupt) — callers
    must treat None as "no usable key", never raise it up to a response."""
    try:
        return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        return None
