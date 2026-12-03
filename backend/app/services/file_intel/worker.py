"""Isolated extraction worker:  python -m app.services.file_intel.worker  (JSON on stdin).

Run by extract.py in a child process with: an empty working directory (so no
.env is found), a minimal environment (no server secrets), CPU / memory / file
size rlimits (POSIX), and a wall-clock timeout enforced by the parent. It never
imports the server configuration. It prints exactly one JSON object.
"""
from __future__ import annotations

import json
import sys


def _apply_limits(limits: dict) -> None:
    try:
        import resource
    except ImportError:          # Windows: the parent's timeout still applies
        return
    mem = int(limits.get("memory_limit_mb", 2048)) * 1024 * 1024
    file_limit = int(limits.get("worker_file_limit_mb", 256)) * 1024 * 1024
    for res, val in ((resource.RLIMIT_AS, mem), (resource.RLIMIT_CPU, int(limits.get("cpu_seconds", 40))),
                     (resource.RLIMIT_FSIZE, file_limit)):
        try:
            resource.setrlimit(res, (val, val))
        except (ValueError, OSError):
            pass


def main() -> int:
    req = json.loads(sys.stdin.read())
    limits = req["limits"]
    _apply_limits(limits)
    from app.services.file_intel import extractors as x
    from app.services.file_intel.zip_inspect import inspect_zip

    handlers = {
        "pdf": x.extract_pdf, "docx": x.extract_docx, "xlsx": x.extract_xlsx, "pptx": x.extract_pptx,
        "legacy_doc": lambda p, l: x.extract_legacy_office(p, l, "legacy_doc"),
        "legacy_xls": lambda p, l: x.extract_legacy_office(p, l, "legacy_xls"),
        "legacy_ppt": lambda p, l: x.extract_legacy_office(p, l, "legacy_ppt"),
        "csv": x.extract_csv, "zip": inspect_zip, "image": x.inspect_image,
        "text": lambda p, l: x.extract_text_file(p, l, "text"), "code": lambda p, l: x.extract_text_file(p, l, "code"),
    }
    try:
        ex = handlers[req["kind"]](req["path"], limits)
        out = {"ok": True, "text": ex.text, "page_count": ex.page_count, "warnings": ex.warnings,
               "truncated": ex.truncated, "meta": ex.meta}
    except x.ExtractionError as exc:
        out = {"ok": False, "error": str(exc)}
    except MemoryError:
        out = {"ok": False, "error": "The file needs more memory to process than is allowed."}
    except Exception:  # noqa: BLE001 - the USER gets a generic message; the traceback goes to stderr (server log only)
        import traceback
        traceback.print_exc(file=sys.stderr)
        out = {"ok": False, "error": "The file could not be processed."}
    sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
