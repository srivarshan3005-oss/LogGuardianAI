"""
Phase 7 — workflow scheduler advisory lock + observability regression tests.

Scheduler lock: workflow_engine.scheduler_loop previously had no
cross-process mutual exclusion, unlike infrastructure/sync.py's sync_loop.
On a horizontally-scaled deployment, every replica would independently fire
the same due schedules/metric triggers on every tick. Mirrors sync.py's
already-tested pg_try_advisory_lock pattern exactly, under a distinct lock
key (SCHEDULER_LOCK_KEY) so the two independent background loops never
block each other.

Observability: per-request X-Request-ID correlation (app/request_context.py
+ the middleware in app/main.py), and the JWT-validation-failure /
admin-required-denial log lines added to app/security.py.
"""
import asyncio
import logging

import pytest

from app.database import SessionLocal
from app.services import workflow_engine


# ---------------------------------------------------------------------------
# Advisory lock — acquisition / mutual exclusion / release
# ---------------------------------------------------------------------------

def test_scheduler_advisory_lock_prevents_concurrent_acquisition(db_session):
    other = SessionLocal()
    try:
        assert workflow_engine.try_acquire_scheduler_lock(db_session) is True
        # A second, independent connection must NOT be able to acquire the
        # same session-level advisory lock while the first holds it.
        assert workflow_engine.try_acquire_scheduler_lock(other) is False
    finally:
        workflow_engine.release_scheduler_lock(db_session)
        other.close()

    # Once released, a fresh connection can acquire it again.
    another = SessionLocal()
    try:
        assert workflow_engine.try_acquire_scheduler_lock(another) is True
    finally:
        workflow_engine.release_scheduler_lock(another)
        another.close()


def test_scheduler_lock_key_distinct_from_infra_sync_lock_key():
    """The two background loops must never contend on the same key — each
    was designed to run/skip independently of the other."""
    from app.services.infrastructure.sync import SYNC_LOCK_KEY
    assert workflow_engine.SCHEDULER_LOCK_KEY != SYNC_LOCK_KEY


def test_scheduler_lock_release_is_safe_when_not_held(db_session):
    """release_scheduler_lock must not raise even if called without a
    matching acquire (defensive — mirrors release_sync_lock's try/except)."""
    workflow_engine.release_scheduler_lock(db_session)  # must not raise


# ---------------------------------------------------------------------------
# scheduler_loop behavior
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_scheduler_loop_skips_iteration_when_lock_already_held(monkeypatch):
    """A worker that can't acquire the advisory lock must do no work that cycle."""
    calls = {"n": 0}

    def _fake_check_due_schedules(db):
        calls["n"] += 1
        return []

    monkeypatch.setattr(workflow_engine, "check_due_schedules", _fake_check_due_schedules)
    monkeypatch.setattr(workflow_engine, "check_metric_triggers", lambda db: [])
    monkeypatch.setattr(workflow_engine, "try_acquire_scheduler_lock", lambda db: False)  # simulate another worker

    task = asyncio.create_task(workflow_engine.scheduler_loop(interval_seconds=0.01))
    await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    assert calls["n"] == 0  # check_due_schedules was never invoked


@pytest.mark.asyncio
async def test_scheduler_loop_runs_work_when_lock_acquired(monkeypatch):
    calls = {"n": 0}

    def _fake_check_due_schedules(db):
        calls["n"] += 1
        return []

    monkeypatch.setattr(workflow_engine, "check_due_schedules", _fake_check_due_schedules)
    monkeypatch.setattr(workflow_engine, "check_metric_triggers", lambda db: [])

    task = asyncio.create_task(workflow_engine.scheduler_loop(interval_seconds=0.01))
    await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    assert calls["n"] > 0


@pytest.mark.asyncio
async def test_scheduler_loop_releases_lock_even_when_work_raises(monkeypatch):
    """If check_due_schedules blows up, the lock must still be released —
    otherwise every future tick (from this or any other worker) would find
    the lock permanently held and silently do nothing forever."""
    def _boom(db):
        raise RuntimeError("simulated failure mid-tick")

    monkeypatch.setattr(workflow_engine, "check_due_schedules", _boom)
    monkeypatch.setattr(workflow_engine, "check_metric_triggers", lambda db: [])

    task = asyncio.create_task(workflow_engine.scheduler_loop(interval_seconds=0.01))
    await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    # The lock must be free again — acquirable from a brand-new connection.
    probe = SessionLocal()
    try:
        assert workflow_engine.try_acquire_scheduler_lock(probe) is True
    finally:
        workflow_engine.release_scheduler_lock(probe)
        probe.close()


@pytest.mark.asyncio
async def test_scheduler_loop_survives_iteration_exception_and_keeps_running(monkeypatch, caplog):
    """One bad iteration must not kill the loop — it should log and keep
    ticking (matches infrastructure sync_loop's identical guarantee)."""
    calls = {"n": 0}

    def _flaky(db):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom on first tick only")
        return []

    monkeypatch.setattr(workflow_engine, "check_due_schedules", _flaky)
    monkeypatch.setattr(workflow_engine, "check_metric_triggers", lambda db: [])

    with caplog.at_level(logging.ERROR, logger="logguardian.workflow_engine"):
        task = asyncio.create_task(workflow_engine.scheduler_loop(interval_seconds=0.01))
        await asyncio.sleep(0.08)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    assert calls["n"] >= 2  # survived the RuntimeError and ticked again
    assert any("scheduler_loop iteration failed" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_scheduler_loop_cancellation_is_clean(monkeypatch):
    """Cancelling the task must raise CancelledError out of the await
    (never get swallowed by `except Exception`), and the task must
    actually stop — no zombie loop left running after cancellation."""
    calls = {"n": 0}

    def _count(db):
        calls["n"] += 1
        return []

    monkeypatch.setattr(workflow_engine, "check_due_schedules", _count)
    monkeypatch.setattr(workflow_engine, "check_metric_triggers", lambda db: [])

    task = asyncio.create_task(workflow_engine.scheduler_loop(interval_seconds=0.01))
    await asyncio.sleep(0.03)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert task.done()
    n_at_cancel = calls["n"]
    await asyncio.sleep(0.05)
    assert calls["n"] == n_at_cancel  # no further ticks after cancellation


# ---------------------------------------------------------------------------
# Observability — request ID
# ---------------------------------------------------------------------------

def test_request_id_generated_when_absent(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert "X-Request-ID" in resp.headers
    assert len(resp.headers["X-Request-ID"]) > 0


def test_request_id_preserved_when_supplied(client):
    resp = client.get("/api/health", headers={"X-Request-ID": "test-fixed-id-12345"})
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "test-fixed-id-12345"


def test_two_requests_get_different_generated_request_ids(client):
    r1 = client.get("/api/health")
    r2 = client.get("/api/health")
    assert r1.headers["X-Request-ID"] != r2.headers["X-Request-ID"]


def test_request_id_reaches_logging_context(client, monkeypatch, caplog):
    """A log line emitted while handling a request must carry that
    request's ID via the RequestIdFilter/ContextVar plumbing."""
    from app.routers import health as health_router
    from app.request_context import request_id_var

    captured = {}

    real_get = health_router.system_health.check_database

    def _spy_check_database(db):
        captured["request_id_seen"] = request_id_var.get()
        return real_get(db)

    monkeypatch.setattr(health_router.system_health, "check_database", _spy_check_database)

    resp = client.get("/api/health/ready", headers={"X-Request-ID": "trace-me-98765"})
    assert resp.status_code == 200
    assert captured["request_id_seen"] == "trace-me-98765"
    # And outside any request, the ContextVar reads back to its default.
    assert request_id_var.get() == "-"


# ---------------------------------------------------------------------------
# Observability — auth failure logging (no credential material logged)
# ---------------------------------------------------------------------------

def test_jwt_validation_failure_is_logged_without_exposing_token(client, caplog):
    bogus_token = "this.is.not.a.valid.jwt.at.all"
    with caplog.at_level(logging.WARNING, logger="logguardian.security"):
        resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {bogus_token}"})
    assert resp.status_code == 401

    messages = [r.message for r in caplog.records]
    assert any("rejected token" in m for m in messages)
    # The raw bogus token/credential must never appear in a log message.
    assert not any(bogus_token in m for m in messages)


def test_admin_denial_is_logged_without_exposing_credentials(client, auth_headers, caplog):
    """A non-admin user hitting an admin-only endpoint must produce a log
    line naming who was denied, but never their password/token."""
    headers, username = auth_headers
    with caplog.at_level(logging.WARNING, logger="logguardian.security"):
        resp = client.post("/api/incidents/rebuild", headers=headers)
    assert resp.status_code == 403

    messages = [r.message for r in caplog.records]
    assert any("admin-required endpoint denied" in m and username in m for m in messages)
    # No Authorization header / bearer token value should ever be logged.
    auth_header_value = headers.get("Authorization", "")
    token_part = auth_header_value.replace("Bearer ", "")
    assert token_part and not any(token_part in m for m in messages)
