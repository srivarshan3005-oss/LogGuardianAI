"""Local trust store: which publisher keys (and revocation authorities) are trusted.

The trust store is *administrator-controlled configuration*. It is deliberately
not self-signed: an attacker who can write it has already defeated the host.

Key rotation model
------------------
A publisher may hold several keys. ``active`` keys verify new packages.
``retired`` keys still verify (so already-published releases keep working) but
verification adds a warning. Keys may carry ``not_before`` / ``not_after``
windows that are enforced at verification time. A key can only belong to one
publisher. Compromised keys are handled by the signed revocation list, which
overrides everything in this file.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .canonical import b64e, format_time, parse_time, strict_json_loads, utcnow
from .errors import TrustError
from .errors import SignatureError
from .signing import parse_public_key_doc

MAX_TRUST_BYTES = 1024 * 1024
PUBLISHER_ID_RE = re.compile(r"^[a-z][a-z0-9-]{2,63}$")
STATUSES = frozenset({"active", "retired"})


@dataclass(frozen=True)
class TrustedKey:
    key_id: str
    public_raw: bytes
    status: str = "active"
    not_before: datetime | None = None
    not_after: datetime | None = None

    def to_dict(self) -> dict:
        d = {"key_id": self.key_id, "public_key": b64e(self.public_raw), "status": self.status}
        if self.not_before:
            d["not_before"] = format_time(self.not_before)
        if self.not_after:
            d["not_after"] = format_time(self.not_after)
        return d


def _key_from_dict(d: Any, where: str) -> TrustedKey:
    if not isinstance(d, dict) or not {"key_id", "public_key"} <= set(d) \
            or set(d) - {"key_id", "public_key", "status", "not_before", "not_after"}:
        raise TrustError(f"{where}: malformed key entry")
    try:
        kid, raw = parse_public_key_doc({"schema": 1, "algorithm": "ed25519",
                                          "key_id": d["key_id"], "public_key": d["public_key"]})
    except SignatureError as exc:
        raise TrustError(f"{where}: {exc}") from None
    status = d.get("status", "active")
    if status not in STATUSES:
        raise TrustError(f"{where}: status must be active or retired")
    try:
        nb = parse_time(d["not_before"]) if "not_before" in d else None
        na = parse_time(d["not_after"]) if "not_after" in d else None
    except ValueError as exc:
        raise TrustError(f"{where}: {exc}") from None
    if nb and na and na <= nb:
        raise TrustError(f"{where}: not_after must be after not_before")
    return TrustedKey(kid, raw, status, nb, na)


class TrustStore:
    def __init__(self) -> None:
        self.publishers: dict[str, dict] = {}              # id -> {"name": str, "keys": {key_id: TrustedKey}}
        self.revocation_authorities: dict[str, TrustedKey] = {}

    # ----- queries -------------------------------------------------------
    def _owner_of(self, key_id: str) -> str | None:
        for pid, p in self.publishers.items():
            if key_id in p["keys"]:
                return pid
        if key_id in self.revocation_authorities:
            return "<revocation-authority>"
        return None

    def publisher_key(self, publisher_id: str, key_id: str,
                      now: datetime | None = None) -> tuple[TrustedKey, list[str]]:
        """Return the trusted key or raise TrustError. Second value = warnings."""
        now = now or utcnow()
        pub = self.publishers.get(publisher_id)
        if pub is None:
            raise TrustError(f"publisher {publisher_id!r} is not in the trust store")
        key = pub["keys"].get(key_id)
        if key is None:
            raise TrustError(f"key {key_id[:12]}... is not trusted for publisher {publisher_id!r}")
        if key.not_before and now < key.not_before:
            raise TrustError("signing key is not yet valid")
        if key.not_after and now > key.not_after:
            raise TrustError("signing key has expired")
        warnings = []
        if key.status == "retired":
            warnings.append("package is signed with a retired key; ask the publisher for a release signed with the current key")
        return key, warnings

    def authority_key(self, key_id: str, now: datetime | None = None) -> TrustedKey:
        now = now or utcnow()
        key = self.revocation_authorities.get(key_id)
        if key is None:
            raise TrustError("revocation list is not signed by a trusted revocation authority")
        if key.not_before and now < key.not_before:
            raise TrustError("revocation authority key is not yet valid")
        if key.not_after and now > key.not_after:
            raise TrustError("revocation authority key has expired")
        return key

    # ----- mutation ------------------------------------------------------
    def add_publisher_key(self, publisher_id: str, publisher_name: str, key: TrustedKey) -> None:
        if not PUBLISHER_ID_RE.fullmatch(publisher_id or ""):
            raise TrustError("invalid publisher id")
        if not isinstance(publisher_name, str) or not 1 <= len(publisher_name.strip()) <= 120:
            raise TrustError("invalid publisher name")
        owner = self._owner_of(key.key_id)
        if owner is not None and owner != publisher_id:
            raise TrustError("this key is already trusted for a different principal")
        pub = self.publishers.setdefault(publisher_id, {"name": publisher_name, "keys": {}})
        pub["name"] = publisher_name
        pub["keys"][key.key_id] = key

    def add_revocation_authority(self, key: TrustedKey) -> None:
        owner = self._owner_of(key.key_id)
        if owner is not None and owner != "<revocation-authority>":
            raise TrustError("this key is already trusted as a publisher key")
        self.revocation_authorities[key.key_id] = key

    def retire_key(self, publisher_id: str, key_id: str) -> None:
        pub = self.publishers.get(publisher_id)
        if not pub or key_id not in pub["keys"]:
            raise TrustError("unknown publisher key")
        k = pub["keys"][key_id]
        pub["keys"][key_id] = TrustedKey(k.key_id, k.public_raw, "retired", k.not_before, k.not_after)

    def remove_key(self, publisher_id: str, key_id: str) -> None:
        pub = self.publishers.get(publisher_id)
        if not pub or key_id not in pub["keys"]:
            raise TrustError("unknown publisher key")
        del pub["keys"][key_id]

    # ----- (de)serialisation --------------------------------------------
    def to_dict(self) -> dict:
        return {
            "schema": 1,
            "publishers": {pid: {"name": p["name"], "keys": [k.to_dict() for k in p["keys"].values()]}
                           for pid, p in sorted(self.publishers.items())},
            "revocation_authorities": [k.to_dict() for k in self.revocation_authorities.values()],
        }

    @classmethod
    def from_dict(cls, d: Any) -> "TrustStore":
        if not isinstance(d, dict) or set(d) != {"schema", "publishers", "revocation_authorities"} \
                or d["schema"] != 1 or not isinstance(d["publishers"], dict) \
                or not isinstance(d["revocation_authorities"], list):
            raise TrustError("malformed trust store")
        ts = cls()
        for pid, p in d["publishers"].items():
            if not isinstance(p, dict) or set(p) != {"name", "keys"} or not isinstance(p["keys"], list):
                raise TrustError("malformed publisher entry")
            for k in p["keys"]:
                ts.add_publisher_key(pid, p["name"], _key_from_dict(k, f"publisher {pid}"))
        for k in d["revocation_authorities"]:
            ts.add_revocation_authority(_key_from_dict(k, "revocation authority"))
        return ts

    @classmethod
    def load(cls, path: str) -> "TrustStore":
        try:
            with open(path, "rb") as fh:
                data = fh.read(MAX_TRUST_BYTES + 1)
        except OSError:
            raise TrustError("cannot read trust store") from None
        try:
            return cls.from_dict(strict_json_loads(data, max_bytes=MAX_TRUST_BYTES, what="trust store"))
        except ValueError as exc:
            raise TrustError(str(exc)) from None

    def save(self, path: str) -> None:
        atomic_write(path, json.dumps(self.to_dict(), indent=2, sort_keys=True).encode() + b"\n")


def atomic_write(path: str, data: bytes) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
