"""The chat migration applies on a brand-new database, is reversible, and matches the models."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import settings

BACKEND = Path(__file__).resolve().parents[1]
M1_TABLES = {"chat_folders", "chat_conversations", "chat_conversation_messages"}
M2_TABLES = {"chat_attachments"}
CHAT_TABLES = M1_TABLES | M2_TABLES
M1_REVISION = "m1a2b3c4d5e6"
M1_PARENT_REVISION = "a4f7c19e2b6d"


@pytest.fixture()
def scratch_db_url():
    base = make_url(settings.database_url)
    if not base.drivername.startswith("postgresql"):
        pytest.skip("migration test needs PostgreSQL")
    name = f"lg_mig_{uuid.uuid4().hex[:8]}"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    url = base.set(database=name)
    yield url
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


def alembic(url, *args):
    env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=240)


def chat_tables(url):
    eng = create_engine(url)
    try:
        with eng.connect() as c:
            rows = c.execute(text("select table_name from information_schema.tables where table_name like 'chat\\_%'")).fetchall()
        return {r[0] for r in rows}
    finally:
        eng.dispose()


def test_upgrade_downgrade_upgrade_and_no_model_drift_for_chat_tables(scratch_db_url):
    up = alembic(scratch_db_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr[-2000:]
    assert chat_tables(scratch_db_url) == CHAT_TABLES

    check = alembic(scratch_db_url, "check")
    combined = check.stdout + check.stderr
    # Pre-existing drift in older tables is out of scope here; the chat tables must be clean.
    assert not any(t in combined for t in CHAT_TABLES), combined[-2000:]

    # Step down by explicit revision (NOT "-1": later migrations such as the plugin tables sit above these, so a relative
    # step would remove those instead and silently stop testing the chat migrations). Revision m1a2b3c4d5e6 is Milestone 1;
    # a4f7c19e2b6d is its parent. Downgrading to m1 removes Milestone 2 only; downgrading to its parent removes Milestone 1.
    down = alembic(scratch_db_url, "downgrade", M1_REVISION)
    assert down.returncode == 0, down.stderr[-2000:]
    assert chat_tables(scratch_db_url) == M1_TABLES
    down = alembic(scratch_db_url, "downgrade", M1_PARENT_REVISION)
    assert down.returncode == 0, down.stderr[-2000:]
    assert chat_tables(scratch_db_url) == set()
    again = alembic(scratch_db_url, "upgrade", "head")
    assert again.returncode == 0, again.stderr[-2000:]
    assert chat_tables(scratch_db_url) == CHAT_TABLES
