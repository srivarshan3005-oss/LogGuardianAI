"""Strict JSON parsing and canonical serialisation shared by all signed documents."""
from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import datetime, timezone
from typing import Any

MAX_JSON_DEPTH = 12
_TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def canonical_json(obj: Any) -> bytes:
    """Deterministic JSON bytes (sorted keys, no whitespace, ASCII, no NaN)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate JSON key: {k!r}")
        out[k] = v
    return out


def _reject_constant(name):
    raise ValueError(f"non-finite number not allowed: {name}")


def _depth_ok(obj: Any, limit: int = MAX_JSON_DEPTH) -> bool:
    stack = [(obj, 1)]
    while stack:
        cur, d = stack.pop()
        if d > limit:
            return False
        if isinstance(cur, dict):
            stack.extend((v, d + 1) for v in cur.values())
        elif isinstance(cur, list):
            stack.extend((v, d + 1) for v in cur)
    return True


def strict_json_loads(data: bytes, *, max_bytes: int, what: str = "document") -> Any:
    """Parse untrusted JSON: size bounded, UTF-8 only, no duplicate keys, no NaN,
    bounded nesting. Raises ``ValueError`` with a safe message."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError(f"{what} must be bytes")
    if len(data) > max_bytes:
        raise ValueError(f"{what} exceeds {max_bytes} bytes")
    try:
        text = bytes(data).decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{what} is not valid UTF-8") from None
    if text.startswith("\ufeff"):
        raise ValueError(f"{what} must not start with a byte-order mark")
    try:
        obj = json.loads(text, object_pairs_hook=_no_duplicates,
                         parse_constant=_reject_constant)
    except RecursionError:
        raise ValueError(f"{what} is nested too deeply") from None
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what} is not valid JSON: {exc.msg}") from None
    if not _depth_ok(obj):
        raise ValueError(f"{what} is nested too deeply")
    return obj


def b64e(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def b64d(text: Any, *, expect_len: int | None = None) -> bytes:
    if not isinstance(text, str) or len(text) > 4096:
        raise ValueError("invalid base64 value")
    try:
        raw = base64.b64decode(text.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError):
        raise ValueError("invalid base64 value") from None
    if expect_len is not None and len(raw) != expect_len:
        raise ValueError(f"decoded value must be {expect_len} bytes")
    return raw


def parse_time(value: Any) -> datetime:
    """Strict ``YYYY-MM-DDTHH:MM:SSZ`` (UTC) timestamp parser."""
    if not isinstance(value, str) or not _TIME_RE.fullmatch(value):
        raise ValueError("timestamp must be UTC formatted YYYY-MM-DDTHH:MM:SSZ")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError("timestamp is not a real date/time") from None


def format_time(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)
