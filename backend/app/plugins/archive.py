"""Hardened in-memory reader for plugin package archives (ZIP container).

Defences: path traversal, absolute/Windows/drive paths, backslashes, NUL and
control characters, dot-files, reserved Windows names, symlinks and special
files, directory entries, encrypted entries, exotic compression methods,
duplicate and case/Unicode-colliding names, entry-count / per-file / total
size caps, compression-ratio caps, lying size headers (bounded reads) and
overlapping-entry ("zip quine") layouts.

Nothing is ever written to disk by this module; the verified bytes are
returned as a dict so later stages operate on exactly what was checked.
"""
from __future__ import annotations

import io
import re
import stat
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass

from .errors import ArchiveError

TOP_LEVEL_FILES = frozenset({"manifest.json", "INTEGRITY.json", "SIGNATURE.json"})
PAYLOAD_PREFIX = "files/"
_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_@+-][A-Za-z0-9._@+-]*$")
_WINDOWS_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)})


@dataclass(frozen=True)
class ArchiveLimits:
    max_package_bytes: int = 10 * 1024 * 1024
    max_entries: int = 256
    max_file_bytes: int = 5 * 1024 * 1024
    max_total_bytes: int = 20 * 1024 * 1024
    max_name_length: int = 200
    max_depth: int = 8
    max_ratio: int = 100          # applied to entries larger than ratio_floor
    ratio_floor: int = 100 * 1024


DEFAULT_LIMITS = ArchiveLimits()


def validate_entry_name(name: str, limits: ArchiveLimits = DEFAULT_LIMITS) -> None:
    """Raise ArchiveError unless ``name`` is a safe relative package path."""
    if not isinstance(name, str) or not name:
        raise ArchiveError("empty entry name")
    if len(name) > limits.max_name_length:
        raise ArchiveError("entry name too long")
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in name):
        raise ArchiveError("entry name contains control characters")
    if "\\" in name:
        raise ArchiveError(f"backslash in entry name: {name!r}")
    if name.startswith("/") or name.endswith("/"):
        raise ArchiveError(f"absolute path or directory entry not allowed: {name!r}")
    if not name.isascii():
        raise ArchiveError("non-ASCII entry names are not allowed")
    parts = name.split("/")
    if len(parts) > limits.max_depth:
        raise ArchiveError("entry path too deep")
    for seg in parts:
        if seg in ("", ".", ".."):
            raise ArchiveError(f"path traversal or empty segment in {name!r}")
        if not _SEGMENT_RE.fullmatch(seg):
            raise ArchiveError(f"disallowed characters or hidden file in {name!r}")
        if seg.endswith(".") or seg.endswith(" "):
            raise ArchiveError(f"trailing dot/space in {name!r}")
        if seg.split(".")[0].lower() in _WINDOWS_RESERVED:
            raise ArchiveError(f"reserved device name in {name!r}")
    if name not in TOP_LEVEL_FILES:
        if not name.startswith(PAYLOAD_PREFIX) or len(name) == len(PAYLOAD_PREFIX):
            raise ArchiveError(f"entry outside permitted layout: {name!r}")


def _collision_key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def read_archive(data: bytes, limits: ArchiveLimits = DEFAULT_LIMITS) -> dict[str, bytes]:
    """Validate and fully read a package archive; return ``{name: bytes}``."""
    if not isinstance(data, (bytes, bytearray)):
        raise ArchiveError("package must be bytes")
    if len(data) > limits.max_package_bytes:
        raise ArchiveError("package exceeds maximum size")
    if len(data) < 22:
        raise ArchiveError("not a ZIP archive")
    try:
        zf = zipfile.ZipFile(io.BytesIO(bytes(data)))
    except (zipfile.BadZipFile, NotImplementedError, OSError, ValueError, zlib.error):
        raise ArchiveError("not a valid ZIP archive") from None
    with zf:
        if zf.comment:
            raise ArchiveError("archive comments are not allowed")
        infos = zf.infolist()
        if not infos:
            raise ArchiveError("archive is empty")
        if len(infos) > limits.max_entries:
            raise ArchiveError("too many archive entries")

        seen_exact: set[str] = set()
        seen_fold: set[str] = set()
        declared_total = 0
        for info in infos:
            name = info.filename
            validate_entry_name(name, limits)
            if name in seen_exact:
                raise ArchiveError(f"duplicate entry: {name!r}")
            if _collision_key(name) in seen_fold:
                raise ArchiveError(f"case/Unicode-colliding entry: {name!r}")
            seen_exact.add(name)
            seen_fold.add(_collision_key(name))
            if info.flag_bits & 0x1:
                raise ArchiveError("encrypted entries are not allowed")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ArchiveError("unsupported compression method")
            mode = info.external_attr >> 16
            if mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                raise ArchiveError(f"symlink or special file not allowed: {name!r}")
            if info.is_dir():
                raise ArchiveError("directory entries are not allowed")
            if info.file_size > limits.max_file_bytes:
                raise ArchiveError(f"entry too large: {name!r}")
            if (info.file_size > limits.ratio_floor and info.compress_size > 0
                    and info.file_size / info.compress_size > limits.max_ratio):
                raise ArchiveError(f"suspicious compression ratio: {name!r}")
            declared_total += info.file_size
            if declared_total > limits.max_total_bytes:
                raise ArchiveError("archive expands beyond total size limit")

        # Overlapping local-file regions indicate a crafted (quine/bomb) layout.
        ordered = sorted(infos, key=lambda i: i.header_offset)
        for cur, nxt in zip(ordered, ordered[1:]):
            floor = cur.header_offset + 30 + len(cur.filename.encode("ascii")) + cur.compress_size
            if nxt.header_offset < floor:
                raise ArchiveError("overlapping archive entries")

        out: dict[str, bytes] = {}
        actual_total = 0
        for info in infos:
            try:
                with zf.open(info, "r") as fh:
                    # Read at most declared+1 so a lying header cannot inflate memory.
                    content = fh.read(info.file_size + 1)
            except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError, zlib.error):
                raise ArchiveError(f"corrupt or unreadable entry: {info.filename!r}") from None
            if len(content) != info.file_size:
                raise ArchiveError(f"entry size mismatch: {info.filename!r}")
            actual_total += len(content)
            if actual_total > limits.max_total_bytes:
                raise ArchiveError("archive expands beyond total size limit")
            out[info.filename] = content
    return out


def write_archive(entries: dict[str, bytes], limits: ArchiveLimits = DEFAULT_LIMITS) -> bytes:
    """Deterministically write a package archive (sorted, fixed timestamps)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in sorted(entries):
            validate_entry_name(name, limits)
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = (stat.S_IFREG | 0o644) << 16
            zi.create_system = 3
            zf.writestr(zi, entries[name])
    data = buf.getvalue()
    if len(data) > limits.max_package_bytes:
        raise ArchiveError("package exceeds maximum size")
    return data
