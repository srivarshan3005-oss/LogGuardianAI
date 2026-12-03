"""
Phase 7 — Production Hardening regression tests.

Covers fixes made during the Phase 7 audit:
  - WorkspaceMember (workspace_id, user_id) uniqueness is enforced by the
    schema tests actually build from (Base.metadata.create_all), not just by
    a migration nobody runs in CI.
  - InfrastructureEvent.connection_id / .repository_id use ON DELETE SET
    NULL, matching the migration, so deleting a connection/repository does
    not raise an IntegrityError and orphan events aren't left dangling.
  - The SQLAlchemy engine is configured with pool_pre_ping / pool_recycle.
  - GET /api/health/ready reports readiness based on real DB connectivity
    and never requires authentication.
  - The insecure-default JWT/AI-key-encryption secret guards in
    app/main.py's lifespan actually raise in production and only warn in
    non-production environments.
"""
import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.database import engine
from app.models import (
    Workspace, WorkspaceMember, User, Organization,
    InfrastructureConnection, InfrastructureEvent, Repository,
)


# ---------------------------------------------------------------------------
# 1. WorkspaceMember uniqueness (DB-level, against the ORM-built schema)
# ---------------------------------------------------------------------------

def _make_user(db_session, org_id, suffix):
    u = User(
        username=f"wsmuser{suffix}",
        email=f"wsmuser{suffix}@example.com",
        password_hash="x",
        organization_id=org_id,
    )
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


def test_workspace_member_duplicate_rejected_at_db_level(db_session, test_org):
    suffix = uuid.uuid4().hex[:8]
    owner = _make_user(db_session, test_org.id, f"o{suffix}")
    member = _make_user(db_session, test_org.id, f"m{suffix}")

    ws = Workspace(name=f"WS {suffix}", organization_id=test_org.id, owner_user_id=owner.id)
    db_session.add(ws)
    db_session.commit()
    db_session.refresh(ws)

    db_session.add(WorkspaceMember(workspace_id=ws.id, user_id=member.id, role="member"))
    db_session.commit()

    # A second row for the exact same (workspace_id, user_id) pair must be
    # rejected by the database itself, not merely by the application-level
    # get_membership() pre-check in the router — this is the defense-in-depth
    # backstop against a race between two concurrent add-member requests.
    db_session.add(WorkspaceMember(workspace_id=ws.id, user_id=member.id, role="viewer"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_workspace_member_same_user_different_workspace_allowed(db_session, test_org):
    suffix = uuid.uuid4().hex[:8]
    owner = _make_user(db_session, test_org.id, f"o2{suffix}")
    member = _make_user(db_session, test_org.id, f"m2{suffix}")

    ws1 = Workspace(name=f"WS1 {suffix}", organization_id=test_org.id, owner_user_id=owner.id)
    ws2 = Workspace(name=f"WS2 {suffix}", organization_id=test_org.id, owner_user_id=owner.id)
    db_session.add_all([ws1, ws2])
    db_session.commit()
    db_session.refresh(ws1)
    db_session.refresh(ws2)

    db_session.add(WorkspaceMember(workspace_id=ws1.id, user_id=member.id, role="member"))
    db_session.add(WorkspaceMember(workspace_id=ws2.id, user_id=member.id, role="member"))
    # Must not raise: the uniqueness constraint is scoped to the pair, not
    # the user alone.
    db_session.commit()


# ---------------------------------------------------------------------------
# 2. InfrastructureEvent ON DELETE SET NULL behavior
# ---------------------------------------------------------------------------

def test_deleting_infrastructure_connection_nulls_event_connection_id(db_session, test_org):
    suffix = uuid.uuid4().hex[:8]
    conn = InfrastructureConnection(
        organization_id=test_org.id, name=f"conn-{suffix}", connection_type="docker",
    )
    db_session.add(conn)
    db_session.commit()
    db_session.refresh(conn)

    event = InfrastructureEvent(
        organization_id=test_org.id, connection_id=conn.id,
        source="docker", event_type="container_restart", severity="info",
    )
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)
    assert event.connection_id == conn.id

    # Deleting the connection must not raise an IntegrityError (it would,
    # before the ondelete="SET NULL" fix, under a create_all-built schema)
    # and must leave the event row in place with connection_id nulled out.
    db_session.delete(conn)
    db_session.commit()

    db_session.refresh(event)
    assert event.connection_id is None


def test_deleting_repository_nulls_event_repository_id(db_session, test_org):
    suffix = uuid.uuid4().hex[:8]
    repo = Repository(organization_id=test_org.id, provider="github", owner="octocat", name=f"repo-{suffix}")
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)

    event = InfrastructureEvent(
        organization_id=test_org.id, repository_id=repo.id,
        source="github_actions", event_type="build", severity="info",
    )
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)
    assert event.repository_id == repo.id

    db_session.delete(repo)
    db_session.commit()

    db_session.refresh(event)
    assert event.repository_id is None


# ---------------------------------------------------------------------------
# 3. Database connection pool configuration
# ---------------------------------------------------------------------------

def test_engine_has_pre_ping_and_recycle_configured():
    # Guards against a regression where a future edit to app/database.py
    # drops these — both matter for reliability under a long-lived process
    # sitting behind a load balancer / DB proxy with idle connection limits.
    assert engine.pool._pre_ping is True
    assert engine.pool._recycle == 1800


# ---------------------------------------------------------------------------
# 4. GET /api/health/ready
# ---------------------------------------------------------------------------

def test_health_ready_requires_no_auth_and_reports_healthy_db(client):
    resp = client.get("/api/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["database"]["status"] in ("healthy", "degraded")


def test_health_ready_reports_503_when_db_unreachable(client, monkeypatch):
    from app.services import system_health

    def _broken_check_database(db):
        return {"name": "database", "status": "unhealthy", "latency_ms": None, "detail": "OperationalError"}

    monkeypatch.setattr(system_health, "check_database", _broken_check_database)
    resp = client.get("/api/health/ready")
    assert resp.status_code == 503
    assert resp.json()["status"] == "not_ready"


def test_health_liveness_still_requires_no_auth_and_no_db():
    """Regression guard: liveness must stay dependency-free. Imports the
    route function directly rather than hitting it over HTTP so this test
    can never accidentally pass just because a DB happens to be reachable."""
    from app.routers.health import liveness
    import inspect
    sig = inspect.signature(liveness)
    assert len(sig.parameters) == 0, (
        "liveness() must take no dependencies (no DB, no auth) — it answers "
        "'is the process up', not 'are dependencies healthy'"
    )


# ---------------------------------------------------------------------------
# 5. Production insecure-secret guards (app/main.py lifespan)
# ---------------------------------------------------------------------------

def test_production_boot_rejects_default_jwt_secret(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "jwt_secret", "CHANGE_ME_INSECURE_DEV_SECRET")
    monkeypatch.setattr(settings, "ai_key_encryption_secret", "a-real-looking-secret-value-xyz")

    from app.main import lifespan, app as fastapi_app
    import asyncio

    async def _run():
        async with lifespan(fastapi_app):
            pass

    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        asyncio.run(_run())


def test_production_boot_rejects_default_encryption_secret(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "jwt_secret", "a-real-looking-secret-value-abc-0123456789")
    monkeypatch.setattr(settings, "ai_key_encryption_secret", "CHANGE_ME_INSECURE_ENCRYPTION_SECRET")

    from app.main import lifespan, app as fastapi_app
    import asyncio

    async def _run():
        async with lifespan(fastapi_app):
            pass

    with pytest.raises(RuntimeError, match="AI_KEY_ENCRYPTION_SECRET"):
        asyncio.run(_run())


def test_development_boot_only_warns_on_default_secrets(monkeypatch, caplog):
    """Non-production environments must keep working with the documented
    insecure defaults (so `git clone && run` works out of the box) — only a
    warning, never a hard failure."""
    from app.config import settings
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "jwt_secret", "CHANGE_ME_INSECURE_DEV_SECRET")
    monkeypatch.setattr(settings, "ai_key_encryption_secret", "CHANGE_ME_INSECURE_ENCRYPTION_SECRET")
    # Disable the background loops for this ad-hoc lifespan run — they're
    # already covered/disabled elsewhere via env vars in normal test runs,
    # but this test constructs its own lifespan context directly.
    monkeypatch.setattr(settings, "workflow_scheduler_enabled", False)
    monkeypatch.setattr(settings, "infrastructure_sync_enabled", False)

    from app.main import lifespan, app as fastapi_app
    import asyncio
    import logging

    async def _run():
        async with lifespan(fastapi_app):
            pass

    with caplog.at_level(logging.WARNING, logger="logguardian"):
        asyncio.run(_run())  # must not raise

    messages = " ".join(r.message for r in caplog.records)
    assert "JWT_SECRET" in messages
    assert "AI_KEY_ENCRYPTION_SECRET" in messages
