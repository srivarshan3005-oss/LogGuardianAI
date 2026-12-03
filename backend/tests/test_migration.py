"""
Tests the SQLite -> PostgreSQL migration utility. The end-to-end test builds
a synthetic legacy-schema SQLite file (mirroring the pre-Phase-1 schema,
including JSON-as-text columns) and runs the real migration function against
the test PostgreSQL database, then validates rows, IDs, relationships, and
JSONB conversion — the same check performed manually during development,
now locked in as an automated regression test.
"""
import json
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from scripts.migrate_sqlite_to_postgres import _parse_dt, _parse_json_list, migrate


def test_parse_json_list_handles_valid_json_text():
    assert _parse_json_list('["a", "b"]') == ["a", "b"]


def test_parse_json_list_handles_none():
    assert _parse_json_list(None) == []


def test_parse_json_list_handles_already_a_list():
    assert _parse_json_list(["a"]) == ["a"]


def test_parse_json_list_handles_malformed_text_gracefully():
    assert _parse_json_list("not json") == []


def test_parse_dt_handles_iso_format():
    dt = _parse_dt("2026-01-01T12:00:00")
    assert dt is not None and dt.year == 2026


def test_parse_dt_handles_sqlite_default_format():
    dt = _parse_dt("2026-01-01 12:00:00.123456")
    assert dt is not None


def test_parse_dt_handles_none():
    assert _parse_dt(None) is None


@pytest.fixture()
def legacy_sqlite_file():
    tmpdir = tempfile.mkdtemp()
    path = Path(tmpdir) / "legacy.db"
    conn = sqlite3.connect(str(path))
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT, email TEXT, password_hash TEXT,
            role TEXT, display_name TEXT, avatar_data TEXT, reset_token_hash TEXT,
            reset_token_expires TEXT, created_at TEXT);
        CREATE TABLE incidents (id TEXT PRIMARY KEY, title TEXT, service TEXT, module TEXT,
            severity TEXT, count INTEGER, score REAL, first_seen TEXT, last_seen TEXT,
            sample_raw TEXT, status TEXT);
        CREATE TABLE log_entries (id TEXT PRIMARY KEY, timestamp TEXT, level TEXT, service TEXT,
            module TEXT, message TEXT, raw TEXT, incident_id TEXT);
        CREATE TABLE knowledge_base (id TEXT PRIMARY KEY, title TEXT, service TEXT, severity TEXT,
            root_cause TEXT, fix TEXT, recovery_steps TEXT, eta TEXT, confidence INTEGER,
            tags TEXT, resolved_at TEXT);
        CREATE TABLE analysis_results (id TEXT PRIMARY KEY, incident_id TEXT, root_cause TEXT,
            severity TEXT, business_impact TEXT, affected_services TEXT, fix TEXT,
            code_suggestion TEXT, prevention TEXT, recovery_steps TEXT, eta TEXT,
            confidence INTEGER, source TEXT, created_at TEXT);
    """)
    now = datetime.utcnow()
    c.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,?,?,?)",
              ("USR-migtest1", "migtestuser", "migtest@example.com", "$2b$fake", "user",
               "Mig Test", None, None, None, now.isoformat()))
    c.execute("INSERT INTO incidents VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              ("INC-migtest1", "Test OOM", "mig-service", "JVM", "FATAL", 3, 7.5,
               (now - timedelta(days=2)).isoformat(), now.isoformat(), "OOM sample", "resolved"))
    c.execute("INSERT INTO log_entries VALUES (?,?,?,?,?,?,?,?)",
              ("log-migtest1", now.isoformat(), "FATAL", "mig-service", "JVM",
               "OutOfMemoryError", "raw line", "INC-migtest1"))
    c.execute("INSERT INTO knowledge_base VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              ("KB-migtest1", "Test OOM", "mig-service", "FATAL", "leak", "bounded cache",
               json.dumps(["s1", "s2"]), "10 min", 88, json.dumps(["memory"]),
               (now - timedelta(days=1)).isoformat()))
    c.execute("INSERT INTO analysis_results VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              ("ANL-migtest1", "INC-migtest1", "leak", "FATAL", "high impact",
               json.dumps(["mig-service"]), "bounded cache", "", "add eviction",
               json.dumps(["restart"]), "10 min", 88, "ai", now.isoformat()))
    conn.commit()
    conn.close()
    return str(path)


def test_migration_dry_run_writes_nothing(legacy_sqlite_file, db_session):
    exit_code = migrate(legacy_sqlite_file, "dry-run-org", dry_run=True, force=True)
    assert exit_code == 0
    from app.models import User
    assert db_session.query(User).filter(User.id == "USR-migtest1").first() is None


def test_migration_end_to_end(legacy_sqlite_file, db_session):
    exit_code = migrate(legacy_sqlite_file, "migration-test-org", dry_run=False, force=True)
    assert exit_code == 0

    from app.models import AnalysisResult, Incident, KnowledgeBaseEntry, LogEntry, User

    user = db_session.query(User).filter(User.id == "USR-migtest1").first()
    assert user is not None
    assert user.username == "migtestuser"
    assert user.organization_id is not None

    incident = db_session.query(Incident).filter(Incident.id == "INC-migtest1").first()
    assert incident is not None
    assert incident.status == "resolved"

    log = db_session.query(LogEntry).filter(LogEntry.id == "log-migtest1").first()
    assert log is not None
    assert log.incident_id == "INC-migtest1"  # relationship preserved

    kb = db_session.query(KnowledgeBaseEntry).filter(KnowledgeBaseEntry.id == "KB-migtest1").first()
    assert kb.recovery_steps == ["s1", "s2"]  # JSON-text upgraded to native JSONB list
    assert kb.tags == ["memory"]

    analysis = db_session.query(AnalysisResult).filter(AnalysisResult.id == "ANL-migtest1").first()
    assert analysis.affected_services == ["mig-service"]
    assert analysis.provider == "claude"  # backfilled from source="ai"


def test_migration_missing_file_is_a_noop(tmp_path):
    exit_code = migrate(str(tmp_path / "does_not_exist.db"), "no-file-org", dry_run=False, force=False)
    assert exit_code == 0
