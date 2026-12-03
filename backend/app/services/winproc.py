"""Windows-safe helpers for launching external tools (Piper, FFmpeg, LibreOffice, Node).

Why: several launchers deliberately pass a *minimal* environment to child processes so no server secret leaks. On Linux that
is just PATH/HOME. On Windows a stripped environment also removes SYSTEMROOT (needed by Winsock, crypto and many DLLs) and
TEMP/TMP (needed by Node, LibreOffice and most installers), so the child fails in ways that look like a broken tool.

This module has no third-party imports so it can be unit-tested anywhere. On non-Windows it is a strict no-op: callers get
exactly the environment and path they had before.
"""
from __future__ import annotations

import os
from pathlib import Path

# The only variables copied from the server environment on Windows. None of these can carry a secret.
_WINDOWS_ESSENTIALS = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT")


def is_windows() -> bool:
    return os.name == "nt"


def minimal_env(base: dict[str, str], *, temp_dir: str | os.PathLike | None = None,
                prepend_path: str | os.PathLike | None = None) -> dict[str, str]:
    """Return ``base`` unchanged on POSIX; on Windows add the variables a Windows process needs to start.

    ``temp_dir`` points TEMP/TMP at a private directory (so the child never writes into the shared system temp).
    ``prepend_path`` puts a tool's own directory first on PATH (Windows resolves a tool's DLLs from PATH/its folder).
    """
    if not is_windows():
        return base
    env = dict(base)
    for key in _WINDOWS_ESSENTIALS:
        if key in os.environ and key not in env:
            env[key] = os.environ[key]
    if temp_dir is not None:
        env["TEMP"] = env["TMP"] = str(temp_dir)
    elif "TEMP" in os.environ:
        env.setdefault("TEMP", os.environ["TEMP"])
        env.setdefault("TMP", os.environ.get("TMP", os.environ["TEMP"]))
    if prepend_path is not None:
        # The caller's PATH may be the POSIX placeholder; on Windows always start from the real process PATH.
        env["PATH"] = str(prepend_path) + os.pathsep + os.environ.get("PATH", "")
    elif "PATH" not in env or env["PATH"].startswith("/"):
        env["PATH"] = os.environ.get("PATH", "")
    return env


def resolve_executable(configured: str | os.PathLike) -> Path | None:
    """The runnable file for a configured tool path, or None.

    On Windows the configured value commonly lacks the extension (the default is ``data/voice/piper/piper`` while the
    installer writes ``piper.exe``), so ``.exe`` is tried too. On POSIX the path must exist and be executable as given.
    """
    p = Path(configured)
    candidates = [p]
    if is_windows() and p.suffix.lower() not in (".exe", ".cmd", ".bat", ".com"):
        candidates.append(p.with_name(p.name + ".exe"))
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return c
    return None
