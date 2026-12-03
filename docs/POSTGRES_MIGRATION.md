# PostgreSQL Migration Guide

Phase 1 moved LogGuardian AI from SQLite to PostgreSQL as the only database
the running application uses. This document covers both the schema
migration (Alembic) and the one-time data migration (for anyone who had
real data in the old SQLite file).

## Schema migration (Alembic)

The schema is now managed by Alembic (`backend/alembic/`), not
`Base.metadata.create_all()` alone (though that still runs on startup as a
safety net for a completely fresh database).

```bash
cd backend
alembic upgrade head          # apply all migrations
alembic revision --autogenerate -m "description"   # after changing models.py
```

`alembic/env.py` reads the database URL from `app.config.settings`, not a
hardcoded value in `alembic.ini` — it always migrates the same database the
app actually uses.

Two migrations exist as of Phase 1:
1. `phase1_initial_postgres_schema` — the full initial schema (11 tables).
2. `fix_incident_fk_cascade_behavior` — adds `ON DELETE CASCADE`/`SET NULL`
   to incident foreign keys. **Why this was needed**: `incident_builder.py`
   fully deletes and rebuilds the `incidents` table on every startup and log
   upload. SQLite doesn't enforce foreign keys by default, so this silently
   worked pre-Phase-1. PostgreSQL enforces them by default, which surfaced a
   real latent bug the first time this migration was tested against a
   live database with existing `analysis_results` rows. Fixed at the schema
   level rather than by disabling FK enforcement.

## Data migration (SQLite -> PostgreSQL)

If you have an existing `logguardian.db` SQLite file with real data (users,
incidents, logs, knowledge base, analysis history) from before Phase 1:

```bash
cd backend
python -m scripts.migrate_sqlite_to_postgres --sqlite-path ./logguardian.db
```

**The SQLite file is opened read-only and is never modified or deleted** —
it remains on disk as a backup after migration.

### What's preserved

- **IDs** — every row keeps its exact original ID (e.g. `USR-a1b2c3d4`,
  `INC-e5f6g7h8`) since the schema uses string primary keys, not
  auto-incrementing integers.
- **Relationships** — `log_entries.incident_id` and
  `analysis_results.incident_id` are preserved and validated after
  migration.
- **Timestamps** — copied verbatim, not regenerated.
- **JSON fields** — `affected_services`, `recovery_steps`, `tags` are
  upgraded from JSON-encoded text (the old SQLite representation) to native
  PostgreSQL `JSONB`.
- **Everything is assigned to one organization** (`--organization-slug`,
  default from `DEFAULT_ORGANIZATION_SLUG`), since the pre-Phase-1 schema
  had no tenant concept at all.

### Options

```
--sqlite-path PATH        Source SQLite file (default: from .env)
--organization-slug SLUG  Target organization (default: "default")
--dry-run                 Read and validate only; write nothing
--force                   Migrate even if PostgreSQL already has data
                           (normally refused, to avoid duplicate rows)
```

### Validation

After migration, the script automatically checks:
- Every source row has a corresponding target row.
- Every `log_entries.incident_id` and `analysis_results.incident_id`
  reference resolves to a real incident in the target database.

If validation fails, the script exits non-zero and prints the specific
issues found — it does not silently leave partial or inconsistent data.

### On a fresh install

If no SQLite file exists (or it has zero rows), the script prints a message
and exits cleanly — this is the expected, normal case for a new install; the
app seeds its own demo data on first boot via `app/services/seed_data.py`.

## Rollback

Since the SQLite file is never modified, rolling back to the pre-Phase-1
state means reverting `DATABASE_URL` in `.env` back to the SQLite path and
running the previous version of the application code — the original data is
untouched throughout.

## Milestone 5 additive migration

Milestone 5 adds revision `m5conversation01` after `m4coding0001`. It creates `conversation_summaries`, `user_memories`, and `user_preferences` with foreign keys and ownership indexes. Apply with `alembic upgrade head`; downgrade one revision with `alembic downgrade m4coding0001`, then reapply with `alembic upgrade head`. The migration is additive and does not rewrite existing conversation, user, or message rows. Verify the current head with `alembic current` / `alembic heads` in the configured PostgreSQL environment.
