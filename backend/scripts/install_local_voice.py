#!/usr/bin/env python3
"""Install the free, open-source, offline voice engines into ``data/voice``.

  * Whisper tiny.en (ONNX export, MIT) .......... k2-fsa/sherpa-onnx release 'asr-models'
  * Piper TTS binary (MIT) ...................... rhasspy/piper release 2023.11.14-2
  * Piper voice en-us-lessac-low (see MODEL_CARD) rhasspy/piper release v0.0.2

Everything is downloaded from GitHub release assets over HTTPS and checked against a pinned SHA-256 before it is
extracted. Nothing is installed if a hash does not match. Archive members that would escape the target directory
are refused. Re-running is safe (existing, complete installs are skipped).

    python scripts/install_local_voice.py            # install everything
    python scripts/install_local_voice.py --check    # report only, change nothing
    python scripts/install_local_voice.py --dest D   # install into D instead of data/voice

You also need the Python package (optional extra):  pip install -r requirements-voice.txt
"""
from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

GH = "https://github.com/"
WHISPER = ("sherpa-onnx-whisper-tiny.en.tar.bz2", GH + "k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-tiny.en.tar.bz2",
           "2bd6cf965c8bb3e068ef9fa2191387ee63a9dfa2a4e37582a8109641c20005dd")
PIPER = {
    "linux": ("piper_linux_x86_64.tar.gz", GH + "rhasspy/piper/releases/download/2023.11.14-2/piper_linux_x86_64.tar.gz",
              "a50cb45f355b7af1f6d758c1b360717877ba0a398cc8cbe6d2a7a3a26e225992"),
    "windows": ("piper_windows_amd64.zip", GH + "rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip",
                "f3c58906402b24f3a96d92145f58acba6d86c9b5db896d207f78dc80811efcea"),
}
VOICE = ("voice-en-us-lessac-low.tar.gz", GH + "rhasspy/piper/releases/download/v0.0.2/voice-en-us-lessac-low.tar.gz",
         "003fe040985d00b917ace21b2ccca344c282c53fe9b946991b7b0da52516e1fc")


class InstallError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(url: str, expected: str, dest: Path) -> None:
    if not url.startswith("https://"):
        raise InstallError("refusing non-HTTPS URL")
    req = urllib.request.Request(url, headers={"User-Agent": "LogGuardianAI-installer"})
    with urllib.request.urlopen(req, timeout=60) as r, dest.open("wb") as out:
        shutil.copyfileobj(r, out, 1 << 20)
    got = sha256_file(dest)
    if got != expected:
        dest.unlink(missing_ok=True)
        raise InstallError(f"SHA-256 mismatch for {url}\n  expected {expected}\n  got      {got}")


def _safe_target(root: Path, name: str) -> Path:
    t = (root / name).resolve()
    if root.resolve() not in t.parents and t != root.resolve():
        raise InstallError(f"archive member escapes target directory: {name!r}")
    return t


def extract(archive: Path, root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for m in z.infolist():
                _safe_target(root, m.filename)
            z.extractall(root)
        return
    with tarfile.open(archive) as t:
        for m in t.getmembers():
            _safe_target(root, m.name)
            if m.issym() or m.islnk():
                _safe_target(root, os.path.join(os.path.dirname(m.name), m.linkname))
            if m.isdev():
                raise InstallError(f"refusing device file in archive: {m.name!r}")
        t.extractall(root)


def piper_key() -> str:
    s = platform.system().lower()
    if s == "linux" and platform.machine().lower() in ("x86_64", "amd64"):
        return "linux"
    if s == "windows":
        return "windows"
    raise InstallError(f"no pinned Piper build for {platform.system()} {platform.machine()}; install Piper manually "
                       "and set LOCAL_TTS_PIPER_BINARY")


def piper_binary(dest: Path) -> Path:
    return dest / "piper" / ("piper.exe" if platform.system().lower() == "windows" else "piper")


def status(dest: Path) -> dict:
    w = dest / "sherpa-onnx-whisper-tiny.en"
    voices = list((dest / "voices").glob("*.onnx"))
    try:
        pb = piper_binary(dest)
    except Exception:
        pb = dest / "piper" / "piper"
    return {"whisper": any(w.glob("*-encoder*.onnx")) and any(w.glob("*-tokens.txt")),
            "piper": pb.is_file(), "voice": bool(voices)}


def install(dest: Path) -> None:
    st = status(dest)
    todo = [(k, v) for k, v in (("whisper", WHISPER), ("piper", PIPER[piper_key()]), ("voice", VOICE)) if not st[k]]
    if not todo:
        print("Already installed:", dest)
        return
    with tempfile.TemporaryDirectory(prefix="lg-voice-") as tmp:
        for kind, (fname, url, digest) in todo:
            print(f"Downloading {kind}: {fname}")
            a = Path(tmp) / fname
            download(url, digest, a)
            print("  sha256 verified; extracting")
            extract(a, dest / ("voices" if kind == "voice" else ""))
            a.unlink()
    pb = piper_binary(dest)
    if pb.is_file() and os.name != "nt":
        pb.chmod(0o755)
    print("Installed into", dest, status(dest))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", default="data/voice")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    dest = Path(a.dest)
    if a.check:
        st = status(dest)
        print(st)
        return 0 if all(st.values()) else 1
    try:
        install(dest)
    except (InstallError, OSError, tarfile.TarError, zipfile.BadZipFile) as e:
        print("ERROR:", e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
