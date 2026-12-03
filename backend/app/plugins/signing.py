"""Ed25519 key handling and domain-separated signing (``cryptography`` library, Apache-2.0/BSD).

Private keys are only ever written to a caller-chosen path with mode 0600 and
O_EXCL (never overwritten) and are never placed inside a package. Signatures
are domain-separated so a package signature can never be replayed as a
revocation-list signature, or vice versa.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .canonical import b64d, b64e, canonical_json
from .errors import SignatureError

DOMAIN_PACKAGE = b"LogGuardianAI-plugin-package-v1\n"
DOMAIN_REVOCATION = b"LogGuardianAI-plugin-revocation-v1\n"
KEY_ID_RE = re.compile(r"^[0-9a-f]{64}$")
MIN_PASSPHRASE_LENGTH = 12


def raw_public_bytes(pub: Ed25519PublicKey) -> bytes:
    return pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def key_id_for_raw(raw: bytes) -> str:
    """Key identifier = SHA-256 of the raw 32-byte public key (hex)."""
    return hashlib.sha256(raw).hexdigest()


def generate_private_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def serialize_private_key(priv: Ed25519PrivateKey, passphrase: bytes | None) -> bytes:
    if passphrase is None:
        enc: Any = serialization.NoEncryption()
    else:
        if len(passphrase) < MIN_PASSPHRASE_LENGTH:
            raise SignatureError(f"passphrase must be at least {MIN_PASSPHRASE_LENGTH} characters")
        enc = serialization.BestAvailableEncryption(passphrase)
    return priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, enc)


def load_private_key(pem: bytes, passphrase: bytes | None = None) -> Ed25519PrivateKey:
    try:
        key = serialization.load_pem_private_key(pem, password=passphrase)
    except (ValueError, TypeError):
        raise SignatureError("cannot load private key (wrong passphrase or malformed file)") from None
    if not isinstance(key, Ed25519PrivateKey):
        raise SignatureError("private key is not an Ed25519 key")
    return key


def write_new_private_key(path: str, pem: bytes) -> None:
    """Create ``path`` exclusively with owner-only permissions. Never overwrites."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(pem)
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


def public_key_doc(pub: Ed25519PublicKey) -> dict:
    raw = raw_public_bytes(pub)
    return {"schema": 1, "algorithm": "ed25519", "key_id": key_id_for_raw(raw), "public_key": b64e(raw)}


def parse_public_key_doc(doc: Any) -> tuple[str, bytes]:
    """Validate a public-key document; returns ``(key_id, raw_public_bytes)``."""
    try:
        if not isinstance(doc, dict) or set(doc) != {"schema", "algorithm", "key_id", "public_key"}:
            raise ValueError("unexpected public key document fields")
        if doc["schema"] != 1 or doc["algorithm"] != "ed25519":
            raise ValueError("unsupported public key document")
        raw = b64d(doc["public_key"], expect_len=32)
        kid = key_id_for_raw(raw)
        if doc["key_id"] != kid:
            raise ValueError("key_id does not match the public key")
        Ed25519PublicKey.from_public_bytes(raw)
    except ValueError as exc:
        raise SignatureError(f"invalid public key document: {exc}") from None
    return kid, raw


def sign_document(priv: Ed25519PrivateKey, domain: bytes, doc: dict) -> str:
    return b64e(priv.sign(domain + canonical_json(doc)))


def verify_document(raw_public: bytes, domain: bytes, doc: dict, signature_b64: Any) -> bool:
    """Return True only for a valid Ed25519 signature over ``domain + canonical(doc)``."""
    try:
        sig = b64d(signature_b64, expect_len=64)
        Ed25519PublicKey.from_public_bytes(raw_public).verify(sig, domain + canonical_json(doc))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False
