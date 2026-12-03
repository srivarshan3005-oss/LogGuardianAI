"""Locate and probe the Tesseract executable.

Stdlib-only (plus the stdlib-only winproc helper) so the server, the worker launcher, the OCR self-test and the tests can
all share it without loading application configuration.

Why this exists: the isolated extraction worker runs with a deliberately minimal environment, and on Windows the Tesseract
installer does not necessarily put ``tesseract.exe`` on PATH. The server therefore resolves the executable ONCE, in its own
environment, and hands the absolute path to the worker, which never searches PATH for it.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from app.services import winproc


def _windows_candidates(env=None) -> list[Path]:
    env = os.environ if env is None else env
    roots = [env.get("ProgramFiles"), env.get("ProgramW6432"), env.get("ProgramFiles(x86)")]
    candidates = [Path(root) / "Tesseract-OCR" / "tesseract.exe" for root in roots if root]
    local = env.get("LOCALAPPDATA")
    if local:                                   # per-user installs
        candidates.append(Path(local) / "Programs" / "Tesseract-OCR" / "tesseract.exe")
    return candidates


def find_tesseract(configured: str | None = None) -> str | None:
    """Absolute path of a runnable tesseract, or None.

    ``configured`` (the TESSERACT_CMD setting) wins and is NOT silently replaced by something else when it is wrong, so a
    typo shows up as "unavailable" instead of quietly using a different binary. Without it: PATH, then (Windows only) the
    standard installation folders.
    """
    configured = (configured or "").strip().strip('"')
    if configured:
        direct = winproc.resolve_executable(configured)
        if direct:
            return str(direct.resolve())
        found = shutil.which(configured)
        return str(Path(found).resolve()) if found else None
    found = shutil.which("tesseract")
    if found:
        return str(Path(found).resolve())
    if winproc.is_windows():
        for candidate in _windows_candidates():
            resolved = winproc.resolve_executable(candidate)
            if resolved:
                return str(resolved.resolve())
    return None


def probe(executable: str, timeout: float = 15.0) -> dict:
    """Run ``tesseract --version`` and ``--list-langs``. Never raises; ``error`` explains a failure."""
    out: dict = {"path": executable, "version": None, "languages": [], "error": None}
    try:
        version = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=timeout,
                                 encoding="utf-8", errors="replace")
        first = ((version.stdout or "") + (version.stderr or "")).strip().splitlines()
        out["version"] = first[0].strip() if first else None
        langs = subprocess.run([executable, "--list-langs"], capture_output=True, text=True, timeout=timeout,
                               encoding="utf-8", errors="replace")
        lines = ((langs.stdout or "") + "\n" + (langs.stderr or "")).splitlines()
        out["languages"] = sorted({ln.strip() for ln in lines if ln.strip() and ":" not in ln and " " not in ln.strip()})
    except (OSError, subprocess.SubprocessError) as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def missing_languages(requested: str, available: list[str]) -> list[str]:
    return [lang for lang in requested.split("+") if lang and lang not in available]
