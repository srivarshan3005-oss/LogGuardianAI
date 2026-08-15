"""
Phase 6 — Automatic Infrastructure Sync.

The background counterpart to the on-demand Infrastructure Intelligence
API (app/routers/infrastructure.py): periodically polls every *enabled*
InfrastructureConnection, persists genuinely new/changed InfrastructureEvents
(via events.record_event_if_changed, which is what prevents polling from
spamming duplicate rows), updates each connection's health, and — only for
meaningful, newly-observed events — writes an infrastructure notification
and triggers the existing InfrastructureAgent.

Design notes / what this deliberately reuses instead of reinventing:
  - Collection itself: the existing docker_collector / kubernetes_collector /
    cicd_collector.collect() functions — this module adds no new
    Docker/K8s/CI-CD API calls of its own.
  - Risk detection: the `risks` list each collector already computes
    (restart loops, unhealthy containers, crash loops, unavailable
    replicas, ...). This module does not re-derive risk logic; it turns
    already-detected risks into InfrastructureEvent rows.
  - Notifications: the same "AuditLog row with a namespaced action" pattern
    the Workflow Automation Engine and Collaboration Workspace already use
    (see workflow_engine._step_notification, workspace_service.log_activity)
    — no new notifications table.
  - Agent triggering: the existing InfrastructureAgent
    (app.services.multi_agent), invoked the same way the Agent Coordinator
    already does, and persisted the same way routers/multi_agent.py already
    persists an AgentRun — no second AI/agent pipeline.
  - Scheduling: an asyncio loop started from the app's lifespan, exactly
    like workflow_engine.scheduler_loop — no external scheduler process.

Multi-worker safety: if the app is run with multiple Uvicorn/Gunicorn
workers, every worker's event loop would otherwise run this on its own
timer, each writing/deduping independently but never seeing the others'
just-written rows in the same instant — in the worst case that's a raceable
double-write for the same fingerprint, and always redundant collector load
(a second `docker ps` for the same daemon, a second GitHub Actions API
call). We avoid both with a PostgreSQL session-level advisory lock: only
the worker that acquires SYNC_LOCK_KEY for the duration of one sync cycle
does any work; every other worker's tick that runs concurrently finds the
lock held and returns immediately, having done nothing. No external
locking service required.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import InfrastructureConnection
from app.services.infrastructure import cicd_collector, connections as conn_service, docker_collector, events as events_service, kubernetes_collector

logger = logging.getLogger("logguardian.infrastructure_sync")

# Arbitrary but fixed 63-bit key for pg_try_advisory_lock. Any single
# integer works as long as it's unique across the app's other advisory-lock
# users — currently also workflow_engine.SCHEDULER_LOCK_KEY (8821200) —
# picked once, must never change, or a rolling deploy could briefly run two
# overlapping sync cycles.
SYNC_LOCK_KEY = 8821199

COLLECTORS = {
    "docker": docker_collector,
    "kubernetes": kubernetes_collector,
    "github_actions": cicd_collector,
    "gitlab_ci": cicd_collector,
    "jenkins": cicd_collector,
}

CONNECTED_STATUSES = {"connected"}
FAILURE_STATUSES = {"unavailable", "invalid"}

# risk "type" (from each collector's own risk-detection logic) -> the
# InfrastructureEvent.event_type it becomes.
_DOCKER_RISK_EVENT_TYPES = {
    "restart_loop": "container_restart",
    "unhealthy_container": "health_change",
    "stopped_critical_container": "infrastructure_failure",
    "cpu_pressure": "health_change",
    "memory_pressure": "health_change",
}
_K8S_RISK_EVENT_TYPES = {
    "crash_loop_backoff": "pod_restart",
    "pending_pod": "health_change",
    "failed_pod": "infrastructure_failure",
    "excessive_restarts": "pod_restart",
    "unavailable_replicas": "scaling",
}


# ---------------------------------------------------------------------------
# Advisory locking
# ---------------------------------------------------------------------------

def try_acquire_sync_lock(db: Session) -> bool:
    return bool(db.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": SYNC_LOCK_KEY}).scalar())


def release_sync_lock(db: Session) -> None:
    try:
        db.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": SYNC_LOCK_KEY})
    except Exception:  # noqa: BLE001 - releasing must never raise into the caller's finally block
        logger.exception("failed to release infrastructure sync advisory lock")


# ---------------------------------------------------------------------------
# Connection health
# ---------------------------------------------------------------------------

def _update_connection_health(db: Session, conn: InfrastructureConnection, payload: dict) -> dict:
    """Applies one collection result to the connection's stored health
    fields and returns the health transition ('failure' | 'recovery' |
    None) for the caller to decide whether a notification is warranted.
    Never overwrites status with a fabricated value — `payload["status"]`
    always comes straight from the collector that just ran."""
    previous_status = conn.status
    # A brand-new, never-checked connection defaults to status="unavailable"
    # ("Not yet tested.") — that's an unknown state, not an observed
    # failure, so it must not suppress the notification on its first real
    # failing check. Only a connection that has actually been checked
    # before (last_checked_at set) and was already failing counts as
    # "was_failing" for transition purposes.
    was_failing = (conn.last_checked_at is not None and previous_status in FAILURE_STATUSES) \
        or conn.consecutive_failures > 0
    now = datetime.utcnow()

    conn.status = payload.get("status", "unavailable")
    conn.status_detail = payload.get("detail")
    conn.last_checked_at = now

    transition = None
    if conn.status in CONNECTED_STATUSES:
        conn.last_success_at = now
        if was_failing:
            transition = "recovery"
        conn.consecutive_failures = 0
    else:
        conn.consecutive_failures = (conn.consecutive_failures or 0) + 1
        conn.last_failure_at = now
        if not was_failing:
            transition = "failure"

    db.add(conn)
    db.commit()
    return {"transition": transition, "previous_status": previous_status}


# ---------------------------------------------------------------------------
# Notifications — same "namespaced AuditLog row" pattern as
# workflow_engine._step_notification / workspace_service.log_activity.
# ---------------------------------------------------------------------------

NOTIFICATION_ACTIONS = {
    "infrastructure.critical_event",
    "infrastructure.connection_failure",
    "infrastructure.connection_recovery",
}


def _notify(
    db: Session, *, organization_id: str, action: str, entity_type: str, entity_id: str,
    details: dict, severity: str = "info",
) -> None:
    from app.models import AuditLog

    payload = dict(details)
    payload["severity"] = severity
    db.add(AuditLog(
        organization_id=organization_id, actor_user_id=None, action=f"infrastructure.{action}",
        entity_type=entity_type, entity_id=entity_id, details=payload,
    ))
    db.commit()


# ---------------------------------------------------------------------------
# InfrastructureAgent triggering — only for events tied to a repository
# (SharedContext, which every agent in app.services.multi_agent runs
# against, requires one). Events with no repository_id still get recorded
# and notified on; they just don't have a repository context an agent
# analysis could attach to, so agent analysis is skipped for them — this is
# a real limitation of reusing the existing agent framework as-is, not a
# hidden failure: nothing here fabricates a repository association.
# ---------------------------------------------------------------------------

async def _maybe_trigger_agent(db: Session, event) -> None:
    if not event.repository_id or event.severity not in ("critical", "warning"):
        return
    from app.models import Repository
    from app.routers.multi_agent import _persist_run
    from app.services.multi_agent import coordinator

    repo = db.query(Repository).filter(Repository.id == event.repository_id).first()
    if not repo:
        return
    message = f"Infrastructure event: {event.event_type} on {event.resource or event.source} ({event.severity})."
    try:
        result = await coordinator.run(
            db, repo, message, organization_id=event.organization_id, force_agents=["infrastructure"],
        )
        _persist_run(
            db, repo.id, message, result, organization_id=event.organization_id,
        )
    except Exception:  # noqa: BLE001 - AI/agent failure must never break infrastructure collection
        logger.exception("InfrastructureAgent trigger failed for event %s", event.id)


# ---------------------------------------------------------------------------
# Event derivation per source
# ---------------------------------------------------------------------------

def _record_risk_events(db: Session, conn: InfrastructureConnection, risks: list[dict], risk_map: dict) -> list:
    new_events = []
    for risk in risks:
        event_type = risk_map.get(risk.get("type"))
        if not event_type:
            continue  # an unrecognized risk type is skipped, never guessed at
        event = events_service.record_event_if_changed(
            db, organization_id=conn.organization_id, source=conn.connection_type,
            connection_id=conn.id, event_type=event_type, severity=risk.get("severity", "warning"),
            status=risk.get("type"), resource=risk.get("resource"), namespace=risk.get("namespace"),
            message=risk.get("detail"),
        )
        if event is not None:
            new_events.append(event)
    return new_events


def _normalize_cicd_run(connection_type: str, run: dict) -> dict:
    """Normalizes the three different CI/CD run shapes (github_actions /
    gitlab_ci / jenkins) into one (resource, status, severity, message,
    branch, commit_sha) tuple used for event creation — no provider-specific
    logic leaks past this point."""
    if connection_type == "github_actions":
        resource = run.get("name") or str(run.get("id"))
        status = run.get("status")
        conclusion = run.get("conclusion")
        finished = status == "completed"
        failed = conclusion in ("failure", "timed_out", "cancelled")
        state = conclusion if finished else status
        return {
            "resource": resource, "state": state, "failed": finished and failed,
            "finished": finished, "branch": run.get("branch"), "commit_sha": run.get("commit_sha"),
        }
    if connection_type == "gitlab_ci":
        resource = str(run.get("id"))
        status = run.get("status")
        finished = status in ("success", "failed", "canceled")
        failed = status == "failed"
        return {
            "resource": resource, "state": status, "failed": failed, "finished": finished,
            "branch": run.get("branch"), "commit_sha": run.get("commit_sha"),
        }
    # jenkins
    resource = f"{run.get('job')}#{run.get('build_number')}"
    status = run.get("status")
    finished = status != "building"
    failed = status in ("failure", "aborted")
    return {
        "resource": resource, "state": status, "failed": failed, "finished": finished,
        "branch": None, "commit_sha": None,
    }


def _record_cicd_events(db: Session, conn: InfrastructureConnection, runs: list[dict]) -> list:
    new_events = []
    for raw_run in runs:
        norm = _normalize_cicd_run(conn.connection_type, raw_run)
        if not norm["finished"]:
            continue  # only completed runs are meaningful deployment/build events
        event_type = "cicd_failure" if norm["failed"] else "deployment"
        severity = "critical" if norm["failed"] else "info"
        event = events_service.record_event_if_changed(
            db, organization_id=conn.organization_id, source=conn.connection_type,
            connection_id=conn.id, event_type=event_type, severity=severity,
            status=norm["state"], resource=norm["resource"], branch=norm.get("branch"),
            commit_sha=norm.get("commit_sha"),
            message=f"{conn.name}: {norm['resource']} finished with status '{norm['state']}'.",
        )
        if event is not None:
            new_events.append(event)
    return new_events


# ---------------------------------------------------------------------------
# Per-connection / per-organization sync
# ---------------------------------------------------------------------------

async def sync_connection(db: Session, conn: InfrastructureConnection) -> dict:
    """Collects, updates health, derives+dedupes events, and fires
    notifications/agent triggers for exactly one connection. Isolated: any
    unexpected exception here is caught by the caller so one bad connection
    (malformed config, provider outage, whatever) never stops the rest of
    the organization's connections from syncing."""
    collector = COLLECTORS.get(conn.connection_type)
    if collector is None:
        return {"connection_id": conn.id, "status": "skipped", "reason": "unknown connection_type"}

    payload = await collector.collect(conn)
    health = _update_connection_health(db, conn, payload)

    if health["transition"] == "failure":
        _notify(
            db, organization_id=conn.organization_id, action="connection_failure",
            entity_type="infrastructure_connection", entity_id=conn.id,
            details={"connection_name": conn.name, "connection_type": conn.connection_type,
                     "detail": payload.get("detail")},
            severity="critical",
        )
    elif health["transition"] == "recovery":
        _notify(
            db, organization_id=conn.organization_id, action="connection_recovery",
            entity_type="infrastructure_connection", entity_id=conn.id,
            details={"connection_name": conn.name, "connection_type": conn.connection_type},
            severity="info",
        )

    new_events = []
    if payload.get("status") == "connected":
        if conn.connection_type == "docker":
            new_events = _record_risk_events(db, conn, payload.get("risks", []), _DOCKER_RISK_EVENT_TYPES)
        elif conn.connection_type == "kubernetes":
            new_events = _record_risk_events(db, conn, payload.get("risks", []), _K8S_RISK_EVENT_TYPES)
        else:
            new_events = _record_cicd_events(db, conn, payload.get("runs", []))

    for event in new_events:
        if event.severity == "critical":
            _notify(
                db, organization_id=conn.organization_id, action="critical_event",
                entity_type="infrastructure_event", entity_id=event.id,
                details={"event_type": event.event_type, "resource": event.resource, "message": event.message,
                         "connection_name": conn.name},
                severity="critical",
            )
        try:
            await _maybe_trigger_agent(db, event)
        except Exception:  # noqa: BLE001 - agent trigger failures must never break collection
            logger.exception("agent trigger raised for event %s", event.id)

    return {
        "connection_id": conn.id, "connection_type": conn.connection_type, "status": payload.get("status"),
        "events_created": len(new_events), "health_transition": health["transition"],
    }


async def sync_organization(db: Session, organization_id: str) -> dict:
    conns = [c for c in conn_service.list_connections(db, organization_id) if c.enabled]
    results = []
    for conn in conns:
        try:
            results.append(await sync_connection(db, conn))
        except Exception:  # noqa: BLE001 - one connection's failure must never stop the others
            logger.exception("infrastructure sync failed for connection %s", conn.id)
            results.append({"connection_id": conn.id, "status": "error"})
    return {"organization_id": organization_id, "connections_synced": len(results), "results": results}


async def sync_all(db: Session) -> dict:
    """Syncs every organization that has at least one enabled infrastructure
    connection. Does NOT acquire the advisory lock itself — callers
    (sync_loop, and the manual /sync/run-now endpoint) decide whether
    locking is appropriate for their context."""
    org_ids = [
        row[0] for row in
        db.query(InfrastructureConnection.organization_id).filter(InfrastructureConnection.enabled.is_(True))
        .distinct().all()
    ]
    org_results = []
    for org_id in org_ids:
        org_results.append(await sync_organization(db, org_id))
    return {"organizations_synced": len(org_results), "results": org_results}


# ---------------------------------------------------------------------------
# Background loop — started once from app/main.py's lifespan, mirroring
# workflow_engine.scheduler_loop exactly.
# ---------------------------------------------------------------------------

async def sync_loop(interval_seconds: int = 300) -> None:
    while True:
        try:
            db = SessionLocal()
            try:
                if try_acquire_sync_lock(db):
                    try:
                        await sync_all(db)
                    finally:
                        release_sync_lock(db)
                # else: another worker already holds the lock this cycle — skip, not an error.
            finally:
                db.close()
        except Exception:  # noqa: BLE001 - one bad iteration must never kill the loop
            logger.exception("infrastructure sync_loop iteration failed")
        await asyncio.sleep(interval_seconds)
