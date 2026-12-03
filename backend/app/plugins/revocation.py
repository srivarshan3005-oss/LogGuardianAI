"""Signed revocation list: revoke publisher keys, whole publishers, package versions or digests.

Envelope: ``{"body": {...}, "signature": {"algorithm","key_id","value"}}`` where the
signature is Ed25519 over ``DOMAIN_REVOCATION + canonical_json(body)`` made by a
*revocation authority* key that is present in the local trust store.

Security properties enforced at load time:
* signature by a trusted, currently valid authority key (fail closed otherwise);
* ``issued_at`` not in the future (5 min skew), ``expires_at`` in the future, and a
  maximum validity of 90 days so stale lists cannot be replayed indefinitely;
* monotonic ``sequence`` (rollback protection) via :class:`RevocationState`;
* strict schema, bounded size and entry counts.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .canonical import format_time, parse_time, strict_json_loads, utcnow
from .errors import RevocationListError
from .signing import DOMAIN_REVOCATION, KEY_ID_RE, key_id_for_raw, raw_public_bytes, sign_document, verify_document
from .trust import TrustStore, atomic_write
from .errors import TrustError

MAX_LIST_BYTES = 1024 * 1024
MAX_ENTRIES = 10_000
MAX_VALIDITY = timedelta(days=90)
CLOCK_SKEW = timedelta(minutes=5)
_ID_RE = re.compile(r"^[a-z][a-z0-9-]{2,63}$")
_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


@dataclass
class RevocationList:
    sequence: int
    issued_at: datetime
    expires_at: datetime
    keys: dict = field(default_factory=dict)          # key_id -> reason
    publishers: dict = field(default_factory=dict)    # publisher_id -> reason
    packages: dict = field(default_factory=dict)      # (plugin_id, version) -> reason
    digests: dict = field(default_factory=dict)       # integrity sha256 -> reason

    def key_revoked(self, key_id: str) -> str | None:
        return self.keys.get(key_id)

    def publisher_revoked(self, publisher_id: str) -> str | None:
        return self.publishers.get(publisher_id)

    def package_revoked(self, plugin_id: str, version: str, digest: str) -> str | None:
        return self.packages.get((plugin_id, version)) or self.digests.get(digest)


def _reason_ok(r: Any) -> bool:
    return isinstance(r, str) and 1 <= len(r) <= 200 and all(ord(c) >= 32 for c in r)


def _entries(body: dict, name: str, fields: set[str], check) -> list[dict]:
    items = body[name]
    if not isinstance(items, list) or len(items) > MAX_ENTRIES:
        raise RevocationListError(f"{name} must be a list of at most {MAX_ENTRIES} entries")
    for e in items:
        if not isinstance(e, dict) or set(e) != fields | {"reason", "revoked_at"}:
            raise RevocationListError(f"{name}: malformed entry")
        if not _reason_ok(e["reason"]):
            raise RevocationListError(f"{name}: invalid reason")
        try:
            parse_time(e["revoked_at"])
        except ValueError as exc:
            raise RevocationListError(f"{name}: {exc}") from None
        if not check(e):
            raise RevocationListError(f"{name}: invalid identifier")
    return items


def _parse_body(body: Any) -> RevocationList:
    fields = {"schema", "sequence", "issued_at", "expires_at", "revoked_keys",
              "revoked_publishers", "revoked_packages", "revoked_digests"}
    if not isinstance(body, dict) or set(body) != fields or body["schema"] != 1:
        raise RevocationListError("malformed revocation list body")
    seq = body["sequence"]
    if not isinstance(seq, int) or isinstance(seq, bool) or not 1 <= seq < 2 ** 53:
        raise RevocationListError("sequence must be a positive integer")
    try:
        issued, expires = parse_time(body["issued_at"]), parse_time(body["expires_at"])
    except ValueError as exc:
        raise RevocationListError(str(exc)) from None
    if expires <= issued or expires - issued > MAX_VALIDITY:
        raise RevocationListError("validity window must be positive and at most 90 days")
    rl = RevocationList(seq, issued, expires)
    for e in _entries(body, "revoked_keys", {"key_id"},
                      lambda e: isinstance(e["key_id"], str) and KEY_ID_RE.fullmatch(e["key_id"])):
        rl.keys[e["key_id"]] = e["reason"]
    for e in _entries(body, "revoked_publishers", {"publisher_id"},
                      lambda e: isinstance(e["publisher_id"], str) and _ID_RE.fullmatch(e["publisher_id"])):
        rl.publishers[e["publisher_id"]] = e["reason"]
    for e in _entries(body, "revoked_packages", {"plugin_id", "version"},
                      lambda e: isinstance(e["plugin_id"], str) and _ID_RE.fullmatch(e["plugin_id"])
                      and isinstance(e["version"], str) and _SEMVER.fullmatch(e["version"])):
        rl.packages[(e["plugin_id"], e["version"])] = e["reason"]
    for e in _entries(body, "revoked_digests", {"integrity_sha256"},
                      lambda e: isinstance(e["integrity_sha256"], str) and _DIGEST.fullmatch(e["integrity_sha256"])):
        rl.digests[e["integrity_sha256"]] = e["reason"]
    return rl


def create_revocation_document(priv: Ed25519PrivateKey, *, sequence: int, issued_at: datetime | None = None,
                               valid_days: int = 30, revoked_keys=(), revoked_publishers=(),
                               revoked_packages=(), revoked_digests=(), reason_default: str = "revoked") -> dict:
    """Build and sign a revocation envelope.

    ``revoked_*`` accept plain identifiers: key ids, publisher ids, ``(plugin_id, version)`` pairs,
    and sha256 hex digests. The result is re-validated through the same parser the verifier uses.
    """
    if not _reason_ok(reason_default):
        raise RevocationListError("reason must be 1-200 printable characters")
    issued = issued_at or utcnow()
    stamp = format_time(issued)

    def entry(**kw):
        return {**kw, "reason": reason_default, "revoked_at": stamp}
    body = {
        "schema": 1, "sequence": sequence, "issued_at": stamp,
        "expires_at": format_time(issued + timedelta(days=valid_days)),
        "revoked_keys": [entry(key_id=k) for k in revoked_keys],
        "revoked_publishers": [entry(publisher_id=p) for p in revoked_publishers],
        "revoked_packages": [entry(plugin_id=p, version=v) for p, v in revoked_packages],
        "revoked_digests": [entry(integrity_sha256=d) for d in revoked_digests],
    }
    _parse_body(body)  # refuse to sign something the verifier would reject
    kid = key_id_for_raw(raw_public_bytes(priv.public_key()))
    return {"body": body, "signature": {"algorithm": "ed25519", "key_id": kid,
                                         "value": sign_document(priv, DOMAIN_REVOCATION, body)}}


def verify_revocation_document(data: bytes, trust: TrustStore, *, now: datetime | None = None,
                               min_sequence: int = 0) -> RevocationList:
    """Verify an untrusted revocation list. Raises RevocationListError on any problem."""
    now = now or utcnow()
    try:
        env = strict_json_loads(data, max_bytes=MAX_LIST_BYTES, what="revocation list")
    except ValueError as exc:
        raise RevocationListError(str(exc)) from None
    if not isinstance(env, dict) or set(env) != {"body", "signature"}:
        raise RevocationListError("malformed revocation envelope")
    sig = env["signature"]
    if not isinstance(sig, dict) or set(sig) != {"algorithm", "key_id", "value"} or sig["algorithm"] != "ed25519" \
            or not isinstance(sig["key_id"], str):
        raise RevocationListError("malformed revocation signature")
    try:
        authority = trust.authority_key(sig["key_id"], now)
    except TrustError as exc:
        raise RevocationListError(str(exc)) from None
    if not verify_document(authority.public_raw, DOMAIN_REVOCATION, env["body"], sig["value"]):
        raise RevocationListError("revocation list signature is invalid")
    rl = _parse_body(env["body"])
    if rl.issued_at > now + CLOCK_SKEW:
        raise RevocationListError("revocation list is issued in the future")
    if rl.expires_at <= now:
        raise RevocationListError("revocation list has expired; obtain a fresh list")
    if rl.sequence < min_sequence:
        raise RevocationListError(f"revocation list sequence {rl.sequence} is older than {min_sequence} (rollback rejected)")
    return rl


class RevocationState:
    """Persists the highest accepted sequence number (anti-rollback high-water mark)."""

    def __init__(self, path: str) -> None:
        self.path = path

    def highest(self) -> int:
        if not os.path.exists(self.path):
            return 0
        try:
            with open(self.path, "rb") as fh:
                obj = strict_json_loads(fh.read(4097), max_bytes=4096, what="revocation state")
            v = obj["highest_sequence"]
            if set(obj) != {"highest_sequence"} or not isinstance(v, int) or isinstance(v, bool) or v < 0:
                raise ValueError("bad state")
            return v
        except (OSError, ValueError, KeyError, TypeError):
            raise RevocationListError("revocation state file is corrupt; refusing to continue") from None

    def record(self, sequence: int) -> None:
        if sequence > self.highest():
            atomic_write(self.path, json.dumps({"highest_sequence": sequence}).encode())


def load_revocations(path: str, trust: TrustStore, *, state_path: str | None = None,
                     now: datetime | None = None) -> RevocationList:
    """Load + verify a list from disk, enforcing and updating the rollback high-water mark."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_LIST_BYTES + 1)
    except OSError:
        raise RevocationListError("cannot read revocation list") from None
    state = RevocationState(state_path) if state_path else None
    rl = verify_revocation_document(data, trust, now=now, min_sequence=state.highest() if state else 0)
    if state:
        state.record(rl.sequence)
    return rl
