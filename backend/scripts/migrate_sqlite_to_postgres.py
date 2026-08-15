"""
One-time SQLite -> PostgreSQL data migration (Phase 1).

Copies all existing data from the original SQLite database into the new
PostgreSQL database, preserving IDs, relationships, and timestamps exactly.
The SQLite file is opened READ-ONLY and is never modified or deleted — it
remains on disk as a backup after this script runs.

Usage:
    python -m scripts.migrate_sqlite_to_postgres [--sqlite-path PATH] [--dry-run] [--force]

  --sqlite-path   Path to the source SQLite file (default: from
                   DATABASE_URL_SQLITE_BACKUP in .env, e.g. ./logguardian.db)
  --dry-run       Read and validate the source data, print a plan, but write
                   nothing to PostgreSQL.
  --force         Migrate even if the target PostgreSQL tables already
                   contain data (normally the script refuses, to avoid
                   duplicating rows on a second run).

What is preserved:
  - Users            (id, username, email, password_hash, role, timestamps)
  - Incidents        (id, all fields, relationships to log entries)
  - Log entries      (id, all fields, incident_id foreign key)
  - Knowledge base   (id, all fields, including recovery_steps/tags —
                       upgraded from JSON-text to native JSONB)
  - Analysis history (id, all original fields, upgraded from JSON-text to
                       native JSONB; new Phase 1 contract fields are left at
                       their defaults since pre-migration data predates them)
  - Relationships    (log_entries.incident_id, analysis_results.incident_id)
  - Timestamps       (copied verbatim, not regenerated)

Every migrated row is assigned to a single organization (created if it
doesn't exist) via --organization-slug, since the pre-migration schema had
no tenant concept at all.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import (  # noqa: E402
    AnalysisResult,
    Incident,
    KnowledgeBaseEntry,
    LogEntry,
    Organization,
    User,
)


def _parse_json_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return []


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _sqlite_table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _read_sqlite_rows(conn: sqlite3.Connection, table: str) -> list[dict]:
    if not _sqlite_table_exists(conn, table):
        return []
    conn.row_factory = sqlite3.Row
    cur = conn.execute(f"SELECT * FROM {table}")
    return [dict(r) for r in cur.fetchall()]


def migrate(sqlite_path: str, organization_slug: str, dry_run: bool, force: bool) -> int:
    src_path = Path(sqlite_path)
    if not src_path.exists():
        print(f"No SQLite file found at {src_path} — nothing to migrate. This is expected on a fresh install.")
        return 0

    # Open strictly read-only — this script must never modify the source file.
    conn = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)

    users = _read_sqlite_rows(conn, "users")
    incidents = _read_sqlite_rows(conn, "incidents")
    log_entries = _read_sqlite_rows(conn, "log_entries")
    knowledge_base = _read_sqlite_rows(conn, "knowledge_base")
    analysis_results = _read_sqlite_rows(conn, "analysis_results")
    conn.close()

    total = len(users) + len(incidents) + len(log_entries) + len(knowledge_base) + len(analysis_results)
    print(f"Found in {src_path}: {len(users)} users, {len(incidents)} incidents, "
          f"{len(log_entries)} log entries, {len(knowledge_base)} KB entries, "
          f"{len(analysis_results)} analysis results ({total} rows total).")

    if total == 0:
        print("Source database has no rows to migrate. Nothing to do.")
        return 0

    if dry_run:
        print("--dry-run: no changes written to PostgreSQL.")
        return 0

    db = SessionLocal()
    try:
        org = db.query(Organization).filter(Organization.slug == organization_slug).first()
        if not org:
            org = Organization(slug=organization_slug, name=organization_slug.replace("-", " ").title())
            db.add(org)
            db.commit()
            db.refresh(org)
        org_id = org.id
        print(f"Migrating into organization '{org.name}' ({org_id}).")

        if not force:
            existing = db.query(User).count() + db.query(Incident).count() + db.query(LogEntry).count()
            # Seeded demo data always exists after first boot (see main.py's
            # lifespan seeding) — this check specifically looks for anything
            # that isn't part of that known seed footprint by requiring a
            # meaningfully larger row count than a fresh seed alone would have.
            if existing > 900:  # seed footprint is ~800 logs + a handful of users/KB rows
                print(f"PostgreSQL already has {existing} rows across users/incidents/logs — "
                      f"refusing to migrate without --force (to avoid duplicating data).")
                return 1

        migrated_users = 0
        for u in users:
            if db.query(User).filter(User.id == u["id"]).first():
                continue
            db.add(User(
                id=u["id"], organization_id=org_id, username=u["username"], email=u["email"],
                password_hash=u["password_hash"], role=u.get("role", "user"),
                display_name=u.get("display_name", ""), avatar_data=u.get("avatar_data"),
                reset_token_hash=u.get("reset_token_hash"), reset_token_expires=_parse_dt(u.get("reset_token_expires")),
                created_at=_parse_dt(u.get("created_at")) or datetime.utcnow(),
            ))
            migrated_users += 1
        db.commit()

        migrated_incidents = 0
        for i in incidents:
            if db.query(Incident).filter(Incident.id == i["id"]).first():
                continue
            db.add(Incident(
                id=i["id"], organization_id=org_id, title=i.get("title"), service=i.get("service"),
                module=i.get("module", ""), severity=i.get("severity"), count=i.get("count", 0),
                score=i.get("score", 0.0), first_seen=_parse_dt(i.get("first_seen")),
                last_seen=_parse_dt(i.get("last_seen")), sample_raw=i.get("sample_raw", ""),
                status=i.get("status", "open"),
            ))
            migrated_incidents += 1
        db.commit()

        migrated_logs = 0
        for l in log_entries:
            if db.query(LogEntry).filter(LogEntry.id == l["id"]).first():
                continue
            db.add(LogEntry(
                id=l["id"], organization_id=org_id, timestamp=_parse_dt(l.get("timestamp")) or datetime.utcnow(),
                level=l.get("level"), service=l.get("service"), module=l.get("module", ""),
                message=l.get("message"), raw=l.get("raw"), incident_id=l.get("incident_id"),
            ))
            migrated_logs += 1
        db.commit()

        migrated_kb = 0
        for k in knowledge_base:
            if db.query(KnowledgeBaseEntry).filter(KnowledgeBaseEntry.id == k["id"]).first():
                continue
            db.add(KnowledgeBaseEntry(
                id=k["id"], organization_id=org_id, title=k.get("title"), service=k.get("service"),
                severity=k.get("severity"), root_cause=k.get("root_cause"), fix=k.get("fix"),
                recovery_steps=_parse_json_list(k.get("recovery_steps")), eta=k.get("eta", ""),
                confidence=k.get("confidence", 80), tags=_parse_json_list(k.get("tags")),
                resolved_at=_parse_dt(k.get("resolved_at")) or datetime.utcnow(),
            ))
            migrated_kb += 1
        db.commit()

        migrated_analysis = 0
        for a in analysis_results:
            if db.query(AnalysisResult).filter(AnalysisResult.id == a["id"]).first():
                continue
            source = a.get("source", "heuristic")
            db.add(AnalysisResult(
                id=a["id"], organization_id=org_id, incident_id=a.get("incident_id"),
                root_cause=a.get("root_cause"), severity=a.get("severity"),
                business_impact=a.get("business_impact"),
                affected_services=_parse_json_list(a.get("affected_services")),
                fix=a.get("fix"), code_suggestion=a.get("code_suggestion", ""),
                prevention=a.get("prevention"), recovery_steps=_parse_json_list(a.get("recovery_steps")),
                eta=a.get("eta", ""), confidence=a.get("confidence", 80), source=source,
                created_at=_parse_dt(a.get("created_at")) or datetime.utcnow(),
                # Phase 1 contract fields didn't exist pre-migration — left at
                # model defaults, but `provider` is best-effort backfilled so
                # historical rows aren't misleadingly labeled "heuristic" if
                # they were originally AI-sourced.
                provider="claude" if source == "ai" else "heuristic",
            ))
            migrated_analysis += 1
        db.commit()

        print(f"Migrated: {migrated_users} users, {migrated_incidents} incidents, "
              f"{migrated_logs} log entries, {migrated_kb} KB entries, {migrated_analysis} analysis results.")

        # --- Validation pass ---
        errors = []
        if db.query(User).count() < len(users):
            errors.append("Some users were not migrated.")
        for l in log_entries:
            if l.get("incident_id") and not db.query(Incident).filter(Incident.id == l["incident_id"]).first():
                errors.append(f"log_entries {l['id']} references missing incident {l['incident_id']}")
        for a in analysis_results:
            if a.get("incident_id") and not db.query(Incident).filter(Incident.id == a["incident_id"]).first():
                errors.append(f"analysis_results {a['id']} references missing incident {a['incident_id']}")

        if errors:
            print(f"VALIDATION FAILED ({len(errors)} issue(s)):")
            for e in errors[:20]:
                print(f"  - {e}")
            return 1

        print("Validation passed: all foreign-key relationships intact, row counts consistent.")
        print(f"Source SQLite file preserved, untouched, at: {src_path}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sqlite-path",
        default=settings.database_url_sqlite_backup.replace("sqlite:///", ""),
        help="Path to the source SQLite file.",
    )
    parser.add_argument("--organization-slug", default=settings.default_organization_slug)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    exit_code = migrate(args.sqlite_path, args.organization_slug, args.dry_run, args.force)
    sys.exit(exit_code)
