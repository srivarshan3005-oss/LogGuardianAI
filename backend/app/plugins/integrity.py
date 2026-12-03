"""INTEGRITY.json: SHA-256 digests and sizes of every content file in a package."""
from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any

from .archive import PAYLOAD_PREFIX, TOP_LEVEL_FILES
from .canonical import canonical_json, strict_json_loads
from .errors import IntegrityError

MAX_INTEGRITY_BYTES = 512 * 1024
_HEX = re.compile(r"^[0-9a-f]{64}$")
SIGNED_NAMES = frozenset({"INTEGRITY.json", "SIGNATURE.json"})


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_entries(entries: dict[str, bytes]) -> dict[str, bytes]:
    return {n: b for n, b in entries.items() if n not in SIGNED_NAMES}


def build_integrity(entries: dict[str, bytes]) -> dict:
    content = content_entries(entries)
    if "manifest.json" not in content:
        raise IntegrityError("package has no manifest.json")
    return {"schema": 1, "algorithm": "sha256",
            "files": {n: {"sha256": sha256_hex(b), "size": len(b)} for n, b in sorted(content.items())}}


def integrity_digest(integrity: dict) -> str:
    """The package digest: SHA-256 of the canonical INTEGRITY document."""
    return sha256_hex(canonical_json(integrity))


def parse_integrity(raw: bytes) -> dict:
    try:
        doc = strict_json_loads(raw, max_bytes=MAX_INTEGRITY_BYTES, what="INTEGRITY.json")
    except ValueError as exc:
        raise IntegrityError(str(exc)) from None
    if not isinstance(doc, dict) or set(doc) != {"schema", "algorithm", "files"} \
            or doc["schema"] != 1 or doc["algorithm"] != "sha256" or not isinstance(doc["files"], dict):
        raise IntegrityError("malformed INTEGRITY.json")
    for name, meta in doc["files"].items():
        if name in SIGNED_NAMES or not (name == "manifest.json" or name.startswith(PAYLOAD_PREFIX)):
            raise IntegrityError(f"INTEGRITY.json lists a disallowed file: {name!r}")
        if not isinstance(meta, dict) or set(meta) != {"sha256", "size"} \
                or not isinstance(meta["sha256"], str) or not _HEX.fullmatch(meta["sha256"]) \
                or not isinstance(meta["size"], int) or isinstance(meta["size"], bool) or meta["size"] < 0:
            raise IntegrityError(f"malformed digest entry for {name!r}")
    return doc


def verify_integrity(entries: dict[str, bytes]) -> dict:
    """Check that every content file matches INTEGRITY.json exactly (no extra, no missing).
    Returns the parsed integrity document."""
    if "INTEGRITY.json" not in entries:
        raise IntegrityError("package has no INTEGRITY.json")
    unexpected = set(entries) - TOP_LEVEL_FILES - {n for n in entries if n.startswith(PAYLOAD_PREFIX)}
    if unexpected:
        raise IntegrityError("unexpected entries: " + ", ".join(sorted(unexpected)))
    doc = parse_integrity(entries["INTEGRITY.json"])
    content = content_entries(entries)
    listed, present = set(doc["files"]), set(content)
    if listed != present:
        extra, missing = sorted(present - listed), sorted(listed - present)
        raise IntegrityError(f"file list mismatch (unlisted: {extra[:5]}, missing: {missing[:5]})")
    for name, meta in doc["files"].items():
        blob = content[name]
        if len(blob) != meta["size"] or not hmac.compare_digest(sha256_hex(blob), meta["sha256"]):
            raise IntegrityError(f"digest mismatch for {name!r} (package was modified)")
    # INTEGRITY.json must be in canonical form so one logical document has one byte form
    if entries["INTEGRITY.json"] != canonical_json(doc):
        raise IntegrityError("INTEGRITY.json is not in canonical form")
    return doc
