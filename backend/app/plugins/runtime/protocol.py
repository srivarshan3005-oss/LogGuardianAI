"""Length-prefixed JSON frames and the restricted-schema validator for tool I/O.

Frame: 4-byte big-endian length + UTF-8 JSON object. Frames are size-capped on both ends and
parsed with the strict parser (no duplicate keys / NaN / deep nesting).
"""
from __future__ import annotations

import struct
from typing import Any

from ..canonical import strict_json_loads
from .errors import ProtocolError

HEADER = struct.Struct(">I")


def encode_frame(obj: dict, max_bytes: int) -> bytes:
    import json
    raw = json.dumps(obj, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode("ascii")
    if len(raw) > max_bytes:
        raise ProtocolError("frame exceeds size limit")
    return HEADER.pack(len(raw)) + raw


def decode_payload(raw: bytes, max_bytes: int) -> dict:
    try:
        obj = strict_json_loads(raw, max_bytes=max_bytes, what="frame")
    except ValueError as exc:
        raise ProtocolError(str(exc)) from None
    if not isinstance(obj, dict):
        raise ProtocolError("frame must be a JSON object")
    return obj


class FrameBuffer:
    """Incremental frame parser for a byte stream; rejects oversized frames early."""

    def __init__(self, max_frame: int):
        self.max_frame = max_frame
        self.buf = bytearray()

    def feed(self, data: bytes) -> list[dict]:
        self.buf.extend(data)
        out = []
        while True:
            if len(self.buf) < HEADER.size:
                break
            (n,) = HEADER.unpack_from(self.buf)
            if n > self.max_frame:
                raise ProtocolError("frame length exceeds limit")
            if len(self.buf) < HEADER.size + n:
                break
            payload = bytes(self.buf[HEADER.size:HEADER.size + n])
            del self.buf[:HEADER.size + n]
            out.append(decode_payload(payload, self.max_frame))
        if len(self.buf) > HEADER.size + self.max_frame:
            raise ProtocolError("buffer overflow")
        return out


# ---------------------------------------------------------------- schema validation
def _is_int(v): return isinstance(v, int) and not isinstance(v, bool)
def _is_num(v): return isinstance(v, (int, float)) and not isinstance(v, bool)


_TYPE_CHECK = {"string": lambda v: isinstance(v, str), "integer": _is_int, "number": _is_num,
               "boolean": lambda v: isinstance(v, bool)}
MAX_ARRAY_ITEMS = 1000
MAX_STRING_DEFAULT = 100_000


def validate_against_schema(schema: dict, value: Any, what: str = "value") -> None:
    """Validate ``value`` against the manifest's restricted schema subset.

    Unknown properties are rejected (``additionalProperties`` is always false).
    Raises ProtocolError with a bounded, non-reflective message.
    """
    if not isinstance(value, dict):
        raise ProtocolError(f"{what} must be an object")
    props = schema.get("properties", {})
    extra = set(value) - set(props)
    if extra:
        raise ProtocolError(f"{what} has unexpected fields: {sorted(map(str, extra))[:5]}")
    for req in schema.get("required", []):
        if req not in value:
            raise ProtocolError(f"{what}.{req} is required")
    for k, v in value.items():
        spec = props[k]
        t = spec["type"]
        path = f"{what}.{k}"
        if t == "array":
            if not isinstance(v, list) or len(v) > MAX_ARRAY_ITEMS:
                raise ProtocolError(f"{path} must be an array of at most {MAX_ARRAY_ITEMS} items")
            it = spec["items"]["type"]
            if not all(_TYPE_CHECK[it](x) for x in v):
                raise ProtocolError(f"{path} has items of the wrong type")
            continue
        if not _TYPE_CHECK[t](v):
            raise ProtocolError(f"{path} must be of type {t}")
        if t == "string":
            if len(v) > spec.get("maxLength", MAX_STRING_DEFAULT):
                raise ProtocolError(f"{path} is too long")
        if t in ("integer", "number"):
            if v != v or v in (float("inf"), float("-inf")):
                raise ProtocolError(f"{path} must be finite")
            if "minimum" in spec and v < spec["minimum"]:
                raise ProtocolError(f"{path} below minimum")
            if "maximum" in spec and v > spec["maximum"]:
                raise ProtocolError(f"{path} above maximum")
        if "enum" in spec and v not in spec["enum"]:
            raise ProtocolError(f"{path} is not an allowed value")
