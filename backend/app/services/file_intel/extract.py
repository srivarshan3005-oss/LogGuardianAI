"""Server-side entry point: run the worker process for one stored file."""
from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from app.config import settings
from app.services import winproc
from app.services.file_intel import ocr_locator
from app.services.file_intel.extractors import Extraction, ExtractionError

logger = logging.getLogger("logguardian.fileintel")
BACKEND_DIR = str(Path(__file__).resolve().parents[3])
_MAX_WORKER_OUTPUT = 40 * 1024 * 1024


def limits_from_settings() -> dict:
    return {
        "max_chars": settings.extract_max_chars, "pdf_max_pages": settings.extract_pdf_max_pages,
        "sheet_max_sheets": settings.extract_sheet_max_sheets, "sheet_max_rows": settings.extract_sheet_max_rows,
        "sheet_max_cols": settings.extract_sheet_max_cols, "office_max_uncompressed_mb": settings.extract_office_max_uncompressed_mb,
        "zip_max_entries": settings.zip_max_entries, "zip_max_uncompressed_mb": settings.zip_max_uncompressed_mb,
        "zip_max_ratio": settings.zip_max_ratio, "zip_max_file_read_kb": settings.zip_max_file_read_kb,
        "image_max_pixels": settings.image_max_pixels, "memory_limit_mb": settings.extract_memory_limit_mb,
        "worker_file_limit_mb": settings.extract_worker_file_limit_mb,
        "cpu_seconds": settings.extract_timeout_seconds,
        # OCR. The server resolves Tesseract here, in ITS environment, and passes the absolute path: the worker's own PATH is
        # deliberately minimal, so it must not depend on PATH to find the tool.
        # An explicitly configured but unresolvable path is passed through as-is, so OCR reports "unavailable" instead of
        # quietly using a different tesseract found on PATH.
        "tesseract_cmd": ocr_locator.find_tesseract(settings.tesseract_cmd) or settings.tesseract_cmd.strip() or "",
        "tessdata_prefix": settings.tessdata_prefix, "ocr_languages": settings.ocr_languages,
        "ocr_max_pages": settings.ocr_max_pages, "ocr_max_pixels": settings.ocr_max_pixels,
        "ocr_page_timeout_seconds": settings.ocr_page_timeout_seconds,
        "ocr_time_budget_seconds": settings.ocr_time_budget_seconds,
    }


class ExtractionBusy(ExtractionError):
    """No worker slot became free in time; the caller should answer 503 and the user can simply retry."""


_slots_lock = threading.Lock()
_slots: threading.BoundedSemaphore | None = None


def _worker_slots() -> threading.BoundedSemaphore:
    """Caps simultaneous worker processes. Each one may use up to EXTRACT_MEMORY_LIMIT_MB, so an unbounded number lets a
    burst of uploads exhaust the machine (and on Windows no per-process memory limit exists at all)."""
    global _slots
    with _slots_lock:
        if _slots is None:
            _slots = threading.BoundedSemaphore(max(1, settings.extract_max_concurrent or max(2, (os.cpu_count() or 2) // 2)))
        return _slots


def _clean_env(workdir: str, limits: dict | None = None) -> dict:
    """Minimal worker environment: no server secrets, and every temp file lands in the per-job directory.

    TMPDIR/TEMP/TMP point at `workdir`, which the parent deletes even when it has to kill the worker. Without this the
    OCR engine's temporary page images (rendered pixels of the user's document) were written to the shared system temp
    and survived a killed worker. On Windows `winproc.minimal_env` also restores the variables a process needs to start
    (SYSTEMROOT, WINDIR, COMSPEC, PATHEXT, TEMP/TMP); on POSIX it changes nothing.
    """
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": BACKEND_DIR, "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "TMPDIR": workdir}
    for key in ("SYSTEMROOT", "LANG", "LC_ALL"):     # needed on Windows / for locale
        if key in os.environ:
            env[key] = os.environ[key]
    if limits and limits.get("tessdata_prefix"):
        env["TESSDATA_PREFIX"] = str(limits["tessdata_prefix"])
    return winproc.minimal_env(env, temp_dir=workdir)


def extract_file(kind: str, path: str, limits: dict | None = None, timeout: int | None = None) -> Extraction:
    """Raises ExtractionError (message safe for the user) on any failure."""
    started = time.monotonic()
    limits = dict(limits or limits_from_settings())
    timeout = timeout or settings.extract_timeout_seconds
    # OCR must finish (and report what it skipped) well before the hard kill, otherwise a long scan loses everything.
    ocr_budget = float(limits.get("ocr_time_budget_seconds") or 0) or 0.6 * timeout
    limits["ocr_time_budget_seconds"] = max(1.0, min(ocr_budget, 0.85 * timeout))
    payload = json.dumps({"kind": kind, "path": path, "limits": limits})
    slots = _worker_slots()
    if not slots.acquire(timeout=max(0, settings.extract_queue_seconds)):
        raise ExtractionBusy("The server is busy processing other files. Please try again in a moment.")
    try:
        return _run_worker(kind, payload, limits, timeout, started)
    finally:
        slots.release()


def _run_worker(kind: str, payload: str, limits: dict, timeout: float, started: float) -> Extraction:
    # ignore_cleanup_errors: on Windows a just-killed process can hold a file for a moment; that must not mask the result.
    with tempfile.TemporaryDirectory(prefix="lg-extract-", ignore_cleanup_errors=True) as workdir:
        try:
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            proc = subprocess.Popen(
                [sys.executable, "-m", "app.services.file_intel.worker"], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                cwd=workdir, env=_clean_env(workdir, limits), start_new_session=(os.name != "nt"), creationflags=flags,
            )
            try:
                stdout, stderr = proc.communicate(payload, timeout=timeout)
            except subprocess.TimeoutExpired:
                # OCR/conversion tools are child processes; terminate the complete worker process tree.
                if os.name == "nt":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                                   capture_output=True, timeout=10)
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                proc.communicate()
                raise ExtractionError(f"Processing took longer than {timeout} seconds and was stopped.") from None
            returncode = proc.returncode
        except ExtractionError:
            raise
        except OSError:
            logger.exception("could not start extraction worker")
            raise ExtractionError("File processing is temporarily unavailable.") from None
    if returncode != 0 or not stdout or len(stdout) > _MAX_WORKER_OUTPUT:
        logger.warning("extraction worker failed: rc=%s stderr=%s", returncode, (stderr or "")[-300:])
        raise ExtractionError("The file could not be processed safely (it exceeded a resource limit or is malformed).")
    try:
        out = json.loads(stdout)
    except ValueError:
        raise ExtractionError("The file could not be processed.") from None
    if not out.get("ok"):
        if stderr:
            logger.warning("extraction of %s failed: %s", kind, stderr[-800:])
        raise ExtractionError(out.get("error") or "The file could not be processed.")
    meta = dict(out["meta"] or {})
    if meta.get("ocr_errors") or meta.get("ocr_status") in ("unavailable", "language_missing", "pymupdf_missing"):
        logger.warning("OCR problem for %s upload: status=%s errors=%s", kind, meta.get("ocr_status"), meta.get("ocr_errors"))
    meta.update({"file_type": kind, "extraction_method": ("ocr+pdf_text" if kind == "pdf" else
                 "ocr+image_metadata" if kind == "image" else "libreoffice_conversion" if kind.startswith("legacy_") else kind),
                 "processing_seconds": round(time.monotonic() - started, 3),
                 "quality": "partial" if out["truncated"] or out["warnings"] else "extracted"})
    return Extraction(text=out["text"], page_count=out["page_count"], warnings=out["warnings"],
                      truncated=out["truncated"], meta=meta)
