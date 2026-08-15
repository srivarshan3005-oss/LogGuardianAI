#!/usr/bin/env python3
"""
Waits for the PostgreSQL host:port from DATABASE_URL (backend/.env, or the
DATABASE_URL env var) to accept TCP connections, retrying for a few
seconds. Exits 0 once reachable, exits 1 with a clear, actionable message
if it never becomes reachable.

This app has no SQLite/in-memory fallback — Postgres is a hard
requirement — so failing fast here with a helpful message is much better
than letting `uvicorn app.main:app` crash deep inside SQLAlchemy with a
raw connection-refused traceback.

Usage:
    python3 scripts/wait_for_postgres.py [timeout_seconds]
"""
from __future__ import annotations

import os
import socket
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent


def load_database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        return url

    env_file = ROOT / "backend" / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line.startswith("DATABASE_URL=") and not line.startswith("DATABASE_URL_SQLITE_BACKUP"):
                return line.split("=", 1)[1].strip()

    # Falls back to the same default as backend/app/config.py.
    return "postgresql+psycopg2://postgres:logguardian_dev@localhost:5432/logguardian"


def main() -> None:
    timeout = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
    database_url = load_database_url()
    parsed = urlparse(database_url.replace("postgresql+psycopg2", "postgresql"))
    host = parsed.hostname or "localhost"
    port = parsed.port or 5432

    print(f"Waiting for PostgreSQL at {host}:{port} (from DATABASE_URL)...")
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=2):
                print("PostgreSQL is reachable.")
                return
        except OSError as exc:
            last_error = exc
            time.sleep(1)

    print(
        f"\nERROR: could not reach PostgreSQL at {host}:{port} after {timeout:.0f}s "
        f"({last_error}).\n"
        "This app requires a running PostgreSQL server — there is no SQLite/"
        "in-memory fallback.\n\n"
        "Fastest fix, if you have Docker:\n"
        f"  docker run -d --name logguardian-postgres -p {port}:5432 \\\n"
        "    -e POSTGRES_PASSWORD=logguardian_dev -e POSTGRES_DB=logguardian \\\n"
        "    postgres:16-alpine\n\n"
        "Or use the bundled dev compose file, which starts Postgres for you:\n"
        "  docker-compose -f docker-compose.dev.yml up\n",
        file=sys.stderr,
    )
    sys.exit(1)


if __name__ == "__main__":
    main()
