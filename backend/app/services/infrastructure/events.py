"""InfrastructureEvent creation/query helpers — the shared event store that
Docker/Kubernetes/CI-CD collection writes into and the dashboard/timeline/
agent read from."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import InfrastructureEvent

EVENT_TYPES = (
    "deployment", "build", "test", "rollback", "container_restart", "pod_restart",
    "scaling", "health_change", "cicd_failure", "infrastructure_failure",
)


def record_event(
    db: Session, *, organization_id: str, source: str, event_type: str,
    connection_id: str | None = None, severity: str = "info", status: str | None = None,
    repository_id: str | None = None, environment: str | None = None, service: str | None = None,
    resource: str | None = None, namespace: str | None = None, commit_sha: str | None = None,
    branch: str | None = None, message: str | None = None, metadata: dict | None = None,
    occurred_at: datetime | None = None, commit: bool = True, fingerprint: str | None = None,
) -> InfrastructureEvent:
    event = InfrastructureEvent(
        organization_id=organization_id,
        connection_id=connection_id,
        source=source,
        event_type=event_type,
        severity=severity,
        status=status,
        repository_id=repository_id,
        environment=environment,
        service=service,
        resource=resource,
        namespace=namespace,
        commit_sha=commit_sha,
        branch=branch,
        message=message,
        event_metadata=metadata or {},
        occurred_at=occurred_at or datetime.utcnow(),
        fingerprint=fingerprint,
    )
    db.add(event)
    if commit:
        db.commit()
        db.refresh(event)
    return event


def build_fingerprint(
    *, source: str, event_type: str, connection_id: str | None = None,
    resource: str | None = None, namespace: str | None = None,
) -> str:
    """Deterministic identity key for "the same tracked thing" across polls
    — e.g. "one container on one connection" or "one CI/CD run id". Two
    polls that observe the *same* fingerprint are compared by state
    (status/severity/message) in record_event_if_changed; a change in
    fingerprint always means a different underlying resource, never a
    state change of the same one."""
    parts = [source, connection_id or "", event_type, resource or "", namespace or ""]
    return ":".join(parts)


def record_event_if_changed(
    db: Session, *, organization_id: str, source: str, event_type: str,
    connection_id: str | None = None, severity: str = "info", status: str | None = None,
    repository_id: str | None = None, environment: str | None = None, service: str | None = None,
    resource: str | None = None, namespace: str | None = None, commit_sha: str | None = None,
    branch: str | None = None, message: str | None = None, metadata: dict | None = None,
    occurred_at: datetime | None = None, commit: bool = True,
) -> InfrastructureEvent | None:
    """Automatic-collection entry point for writing events: computes a
    deterministic fingerprint for (source, connection, event_type,
    resource, namespace) and only creates a new InfrastructureEvent row if
    the most recent row with that same fingerprint differs in
    severity/status/message from what was just observed. Returns the new
    event, or None if nothing changed (no row written, no duplicate).

    This is the only thing that makes background polling safe: without it,
    polling every N seconds would create one event per poll forever for
    every steady-state container/pod/run.
    """
    fingerprint = build_fingerprint(
        source=source, event_type=event_type, connection_id=connection_id,
        resource=resource, namespace=namespace,
    )

    # Concurrency guard: this function is read-then-write (SELECT latest
    # row for this fingerprint, decide whether to INSERT) and is only safe
    # against two truly concurrent callers because pg_advisory_xact_lock
    # below serializes them. Without it, two overlapping transactions could
    # both read "no change yet" before either commits and both INSERT —
    # confirmed empirically (repeatable duplicate rows) before this lock was
    # added; every real call path today happens to also be serialized by an
    # earlier UPDATE to the owning InfrastructureConnection row (see
    # sync.sync_connection), but that's an accidental side effect of call
    # order, not a guarantee this function should depend on. Scoped to the
    # transaction (not session-level like SYNC_LOCK_KEY/SCHEDULER_LOCK_KEY)
    # so it releases automatically on commit or rollback — no separate
    # acquire/release/finally bookkeeping needed, and it can safely nest
    # inside sync_connection's already-open transaction. hashtext() folds
    # the arbitrary-length org+fingerprint string into the bigint
    # pg_advisory_xact_lock needs.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"{organization_id}:{fingerprint}"})

    latest = (
        db.query(InfrastructureEvent)
        .filter(
            InfrastructureEvent.organization_id == organization_id,
            InfrastructureEvent.fingerprint == fingerprint,
        )
        .order_by(InfrastructureEvent.occurred_at.desc())
        .first()
    )
    if latest is not None and latest.severity == severity and latest.status == status \
            and (latest.message or None) == (message or None):
        return None  # unchanged state — genuinely nothing new to record

    return record_event(
        db, organization_id=organization_id, source=source, event_type=event_type,
        connection_id=connection_id, severity=severity, status=status, repository_id=repository_id,
        environment=environment, service=service, resource=resource, namespace=namespace,
        commit_sha=commit_sha, branch=branch, message=message, metadata=metadata,
        occurred_at=occurred_at, commit=commit, fingerprint=fingerprint,
    )


def list_events(
    db: Session, organization_id: str, *, source: str | None = None, event_type: str | None = None,
    severity: str | None = None, connection_id: str | None = None, repository_id: str | None = None,
    limit: int = 50, offset: int = 0,
) -> tuple[list[InfrastructureEvent], int]:
    """Returns (page, total_count) — organization_id is always applied so
    cross-tenant events can never leak through a filter combination."""
    query = db.query(InfrastructureEvent).filter(InfrastructureEvent.organization_id == organization_id)
    if source:
        query = query.filter(InfrastructureEvent.source == source)
    if event_type:
        query = query.filter(InfrastructureEvent.event_type == event_type)
    if severity:
        query = query.filter(InfrastructureEvent.severity == severity)
    if connection_id:
        query = query.filter(InfrastructureEvent.connection_id == connection_id)
    if repository_id:
        query = query.filter(InfrastructureEvent.repository_id == repository_id)

    total = query.count()
    limit = max(1, min(limit, 200))
    page = (
        query.order_by(InfrastructureEvent.occurred_at.desc())
        .offset(max(offset, 0))
        .limit(limit)
        .all()
    )
    return page, total


def serialize_event(event: InfrastructureEvent) -> dict:
    return {
        "id": event.id,
        "organization_id": event.organization_id,
        "connection_id": event.connection_id,
        "source": event.source,
        "event_type": event.event_type,
        "severity": event.severity,
        "status": event.status,
        "repository_id": event.repository_id,
        "environment": event.environment,
        "service": event.service,
        "resource": event.resource,
        "namespace": event.namespace,
        "commit_sha": event.commit_sha,
        "branch": event.branch,
        "message": event.message,
        "metadata": event.event_metadata or {},
        "occurred_at": event.occurred_at.isoformat() if event.occurred_at else None,
    }
