#!/usr/bin/env python3
"""Create the PostgreSQL database named in DATABASE_URL if it does not exist yet.

Usage:  python scripts/ensure_database.py [DATABASE_URL]
Reads DATABASE_URL from the argument, the environment, or backend/.env (in that order).
Exit codes: 0 = exists or created, 1 = failed (message on stderr).
Only the database *name* is ever interpolated into SQL, and only after strict validation.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse


def load_url(argv: list[str]) -> str:
    if len(argv) > 1:
        return argv[1]
    if os.environ.get("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    env = Path(__file__).resolve().parent.parent / "backend" / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                return line.split("=", 1)[1].strip()
    raise SystemExit("DATABASE_URL not found (argument, environment or backend/.env).")


def main(argv: list[str]) -> int:
    url = load_url(argv)
    p = urlparse(url.replace("postgresql+psycopg2://", "postgresql://", 1))
    if p.scheme not in ("postgresql", "postgres"):
        print(f"Not a PostgreSQL URL (scheme '{p.scheme}').", file=sys.stderr)
        return 1
    dbname = unquote(p.path.lstrip("/"))
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", dbname):
        print(f"Refusing unsafe database name {dbname!r}.", file=sys.stderr)
        return 1
    import psycopg2
    from psycopg2 import sql
    try:
        conn = psycopg2.connect(host=p.hostname or "localhost", port=p.port or 5432, user=unquote(p.username or ""),
                                password=unquote(p.password or ""), dbname="postgres", connect_timeout=5)
    except Exception as exc:
        print(f"Cannot connect to PostgreSQL: {exc}", file=sys.stderr)
        return 1
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,))
            if cur.fetchone():
                print(f"Database '{dbname}' already exists.")
            else:
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
                print(f"Database '{dbname}' created.")
    except Exception as exc:
        print(f"Could not create database: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
