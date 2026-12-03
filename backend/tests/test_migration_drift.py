"""A brand-new PostgreSQL database migrated to head must match the ORM models exactly (no schema drift),
and the newest migration must be reversible."""
from tests.test_chat_migration import alembic, scratch_db_url  # noqa: F401  (fixture + helper)


def test_head_schema_matches_models_and_last_migration_is_reversible(scratch_db_url):
    up = alembic(scratch_db_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr[-2000:]
    chk = alembic(scratch_db_url, "check")
    assert chk.returncode == 0, "schema drift between migrations and models:\n" + (chk.stdout + chk.stderr)[-3000:]
    heads = alembic(scratch_db_url, "heads")
    assert len([ln for ln in heads.stdout.splitlines() if "(head)" in ln]) == 1, heads.stdout
    down = alembic(scratch_db_url, "downgrade", "-1")
    assert down.returncode == 0, down.stderr[-2000:]
    again = alembic(scratch_db_url, "upgrade", "head")
    assert again.returncode == 0, again.stderr[-2000:]
