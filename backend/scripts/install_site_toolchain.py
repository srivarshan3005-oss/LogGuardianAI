#!/usr/bin/env python3
"""Install the pinned Vite + React toolchain used by the Website Builder's real build step.

Copies ``site_toolchain/package.json`` and ``package-lock.json`` to ``data/site_toolchain`` and runs
``npm ci --ignore-scripts`` there (exact versions from the lockfile, no package install scripts run).
Requires Node.js >= 20.19 and npm. Re-running is safe.

    python scripts/install_site_toolchain.py            # install
    python scripts/install_site_toolchain.py --check    # report only
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "site_toolchain"


def npm_cmd() -> str | None:
    return shutil.which("npm.cmd") or shutil.which("npm")


def installed(dest: Path) -> bool:
    return (dest / "node_modules" / "vite" / "bin" / "vite.js").is_file() and (dest / "node_modules" / "react" / "package.json").is_file()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", default="data/site_toolchain")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    dest = Path(a.dest)
    if a.check:
        ok = installed(dest)
        print("installed" if ok else "not installed")
        return 0 if ok else 1
    if not shutil.which("node") or not npm_cmd():
        print("ERROR: Node.js (>= 20.19) and npm are required: https://nodejs.org/", file=sys.stderr)
        return 2
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(SRC / name, dest / name)
    r = subprocess.run([npm_cmd(), "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=str(dest))
    if r.returncode != 0 or not installed(dest):
        print("ERROR: npm ci failed", file=sys.stderr)
        return 2
    print("Toolchain installed in", dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
