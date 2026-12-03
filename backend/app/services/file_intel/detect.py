"""Decides what an upload is from its extension AND its leading bytes.
The client-supplied Content-Type is never trusted."""
from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass

OFFICE = {".docx": ("docx", "word/"), ".xlsx": ("xlsx", "xl/"), ".pptx": ("pptx", "ppt/")}
IMAGE_SIGS = {
    ".tif": (b"II*\x00", b"MM\x00*"), ".tiff": (b"II*\x00", b"MM\x00*"),
    ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"), ".webp": (b"RIFF",),
}
IMAGE_MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".tif": "image/tiff", ".tiff": "image/tiff"}
TEXT_EXT = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".json", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".properties", ".sql", ".gradle",
}
CODE_EXT = {
    ".py", ".java", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".html", ".htm", ".css", ".scss", ".c", ".h", ".cpp", ".hpp",
    ".cc", ".cs", ".go", ".rs", ".php", ".rb", ".sh", ".bat", ".ps1", ".kt", ".swift", ".r", ".lua", ".vue", ".svelte",
    ".dart", ".scala", ".pl",
}
CSV_EXT = {".csv", ".tsv"}
LEGACY = {".doc": "legacy_doc", ".xls": "legacy_xls", ".ppt": "legacy_ppt"}
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# Kinds the chat accepts as uploads. (ZIPs are inspected, never executed or fully unpacked to disk.)
SUPPORTED_KINDS = ("pdf", "docx", "xlsx", "pptx", "legacy_doc", "legacy_xls", "legacy_ppt", "csv", "text", "code", "zip", "image")


class RejectedUpload(Exception):
    """Carries a message that is safe to show to the user, plus an HTTP status."""

    def __init__(self, message: str, status: int = 415):
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Detected:
    kind: str
    ext: str
    content_type: str


def sanitize_filename(name: str | None) -> str:
    """Display-only name: basename, no control characters, bounded length."""
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = "".join(ch for ch in base if ch.isprintable() and ch not in '<>:"|?*')
    base = base.lstrip(".") or "file"
    root, ext = os.path.splitext(base)
    return (root[: 255 - len(ext)] + ext)[:255]


def _office_ok(path: str, prefix: str) -> bool:
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
    except (zipfile.BadZipFile, OSError):
        return False
    return "[Content_Types].xml" in names and any(n.startswith(prefix) for n in names)


def detect(path: str, filename: str) -> Detected:
    ext = os.path.splitext(filename)[1].lower()
    with open(path, "rb") as fh:
        head = fh.read(8192)

    if ext in LEGACY:
        if not head.startswith(OLE_MAGIC):
            raise RejectedUpload(f"This file has a {ext} name but is not a valid legacy Office compound document.")
        return Detected(LEGACY[ext], ext, "application/x-ole-storage")
    if ext == ".pdf":
        if b"%PDF-" not in head[:1024]:
            raise RejectedUpload("This file has a .pdf name but is not a PDF.")
        return Detected("pdf", ext, "application/pdf")
    if ext in OFFICE:
        kind, prefix = OFFICE[ext]
        if not head.startswith(b"PK\x03\x04") or not _office_ok(path, prefix):
            raise RejectedUpload(f"This file has a {ext} name but is not a valid {kind.upper()} document.")
        return Detected(kind, ext, {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}[kind])
    if ext == ".zip":
        if not head.startswith(b"PK\x03\x04") and not head.startswith(b"PK\x05\x06"):
            raise RejectedUpload("This file has a .zip name but is not a ZIP archive.")
        return Detected("zip", ext, "application/zip")
    if ext in IMAGE_SIGS:
        if not any(head.startswith(sig) for sig in IMAGE_SIGS[ext]) or (ext == ".webp" and head[8:12] != b"WEBP"):
            raise RejectedUpload(f"This file has a {ext} name but is not a valid image.")
        return Detected("image", ext, IMAGE_MEDIA[ext])
    if ext in CSV_EXT | TEXT_EXT | CODE_EXT:
        if b"\x00" in head and not head.startswith((b"\xff\xfe", b"\xfe\xff")):
            raise RejectedUpload("This file looks binary, not text, so it can't be read as a document.")
        kind = "csv" if ext in CSV_EXT else "code" if ext in CODE_EXT else "text"
        return Detected(kind, ext, "text/csv" if kind == "csv" else "text/plain")
    if not ext:
        raise RejectedUpload("Files without an extension aren't supported. Rename it with its real extension (e.g. .txt, .py).")
    raise RejectedUpload(f"{ext} files aren't supported. Supported: PDF, DOC/DOCX, XLS/XLSX, PPT/PPTX, CSV, ZIP, images (PNG/JPG/TIFF/GIF/WebP), and text/code/config files.")
