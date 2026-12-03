"""
API surface for Phase 5 — Infrastructure Intelligence. Connection
management (create/update/delete/test) is admin-only, matching every other
org-management surface in this app (audit log, workspaces admin actions);
the dashboard/read endpoints are available to any authenticated member of
the organization, matching the read side of Repository Intelligence. Every
query is scoped to the caller's own organization_id — there is no path to
another tenant's connections, events, or infrastructure data.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog
from app.security import get_current_user_obj, require_admin_obj
from app.services.infrastructure import aggregator, connections as conn_service, events as events_service, sync as sync_service

router = APIRouter(prefix="/api/infrastructure", tags=["infrastructure"])


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------

class ConnectionCreate(BaseModel):
    name: str
    connection_type: str
    config: dict = {}
    secret: str | None = None


class ConnectionUpdate(BaseModel):
    name: str | None = None
    config: dict | None = None
    secret: str | None = None
    enabled: bool | None = None


def _audit(db: Session, *, organization_id: str, actor_user_id: str, action: str,
           entity_id: str, details: dict | None = None) -> None:
    db.add(AuditLog(
        organization_id=organization_id, actor_user_id=actor_user_id,
        action=f"infrastructure.{action}", entity_type="infrastructure_connection",
        entity_id=entity_id, details=details or {},
    ))
    db.commit()


def _get_connection_or_404(db: Session, connection_id: str, organization_id: str):
    conn = conn_service.get_connection_or_none(db, connection_id, organization_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Infrastructure connection not found")
    return conn


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------

@router.get("/connections")
def list_connections(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return [conn_service.mask_connection(c) for c in conn_service.list_connections(db, user.organization_id)]


@router.post("/connections", status_code=201)
def create_connection(body: ConnectionCreate, db: Session = Depends(get_db), admin=Depends(require_admin_obj)):
    if body.connection_type not in conn_service.CONNECTION_TYPES:
        raise HTTPException(status_code=422, detail=f"connection_type must be one of {conn_service.CONNECTION_TYPES}")
    if not body.name.strip():
        raise HTTPException(status_code=422, detail="name is required")
    conn = conn_service.create_connection(
        db, organization_id=admin.organization_id, created_by_user_id=admin.id,
        name=body.name, connection_type=body.connection_type, config=body.config, secret=body.secret,
    )
    _audit(db, organization_id=admin.organization_id, actor_user_id=admin.id, action="connection.created",
           entity_id=conn.id, details={"connection_type": conn.connection_type, "name": conn.name})
    return conn_service.mask_connection(conn)


@router.get("/connections/{connection_id}")
def get_connection(connection_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    conn = _get_connection_or_404(db, connection_id, user.organization_id)
    return conn_service.mask_connection(conn)


@router.patch("/connections/{connection_id}")
def update_connection(
    connection_id: str, body: ConnectionUpdate,
    db: Session = Depends(get_db), admin=Depends(require_admin_obj),
):
    conn = _get_connection_or_404(db, connection_id, admin.organization_id)
    conn = conn_service.update_connection(
        db, conn, name=body.name, config=body.config, secret=body.secret, enabled=body.enabled,
    )
    _audit(db, organization_id=admin.organization_id, actor_user_id=admin.id, action="connection.updated",
           entity_id=conn.id, details={"fields": [k for k, v in body.dict(exclude_unset=True).items() if k != "secret"]})
    return conn_service.mask_connection(conn)


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(connection_id: str, db: Session = Depends(get_db), admin=Depends(require_admin_obj)):
    conn = _get_connection_or_404(db, connection_id, admin.organization_id)
    _audit(db, organization_id=admin.organization_id, actor_user_id=admin.id, action="connection.deleted",
           entity_id=conn.id, details={"connection_type": conn.connection_type, "name": conn.name})
    conn_service.delete_connection(db, conn)
    return None


@router.post("/connections/{connection_id}/test")
async def test_connection(connection_id: str, db: Session = Depends(get_db), admin=Depends(require_admin_obj)):
    conn = _get_connection_or_404(db, connection_id, admin.organization_id)
    result = await conn_service.test_connection(db, conn)
    _audit(db, organization_id=admin.organization_id, actor_user_id=admin.id, action="connection.tested",
           entity_id=conn.id, details={"result_status": result["status"]})
    return {"connection_id": conn.id, **result}


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@router.get("/overview")
async def infrastructure_overview(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return await aggregator.infrastructure_overview(db, user.organization_id)


@router.get("/docker")
async def docker_health(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return await aggregator.docker_overview(db, user.organization_id)


@router.get("/kubernetes")
async def kubernetes_health(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return await aggregator.kubernetes_overview(db, user.organization_id)


@router.get("/cicd")
async def cicd_health(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return await aggregator.cicd_overview(db, user.organization_id)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

@router.get("/events")
def list_events(
    source: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    connection_id: str | None = Query(default=None),
    repository_id: str | None = Query(default=None),
    limit: int = Query(default=50, gt=0, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    page, total = events_service.list_events(
        db, user.organization_id, source=source, event_type=event_type, severity=severity,
        connection_id=connection_id, repository_id=repository_id, limit=limit, offset=offset,
    )
    return {
        "items": [events_service.serialize_event(e) for e in page],
        "total": total, "limit": limit, "offset": offset,
    }


# ---------------------------------------------------------------------------
# Deployment timeline & correlation
# ---------------------------------------------------------------------------

@router.get("/deployments/timeline")
def deployment_timeline(
    repository_id: str | None = Query(default=None),
    limit: int = Query(default=30, gt=0, le=100),
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    return aggregator.deployment_timeline(db, user.organization_id, repository_id=repository_id, limit=limit)


@router.get("/deployments/{event_id}/correlation")
def deployment_correlation(event_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    result = aggregator.correlate_deployment_with_incident(db, event_id, user.organization_id)
    if not result["found"]:
        raise HTTPException(status_code=404, detail="Deployment event not found")
    return result


# ---------------------------------------------------------------------------
# Automatic sync (Phase 6) — manual trigger + notification feed
# ---------------------------------------------------------------------------

@router.post("/sync/run-now")
async def run_sync_now(db: Session = Depends(get_db), admin=Depends(require_admin_obj)):
    """Manually invokes the same organization sync the background
    sync_loop runs periodically, scoped to the caller's own organization —
    useful for admins/tests that don't want to wait for the next tick.
    Does not take the cross-worker advisory lock (an explicit, authenticated,
    single-organization admin action isn't the unattended multi-worker race
    that lock protects against)."""
    result = await sync_service.sync_organization(db, admin.organization_id)
    return result


@router.get("/notifications/feed")
def infrastructure_notifications(
    limit: int = Query(default=50, le=200), db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Infrastructure notifications (critical events, connection failures,
    connection recoveries), read from the existing AuditLog trail — same
    pattern as GET /api/workflows/notifications/feed, no separate
    notifications table, no fake email/SMS delivery."""
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.organization_id == user.organization_id, AuditLog.action.in_(sync_service.NOTIFICATION_ACTIONS))
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {"id": r.id, "action": r.action, "entity_type": r.entity_type, "entity_id": r.entity_id,
         "details": r.details or {}, "created_at": r.created_at.isoformat() if r.created_at else None}
        for r in rows
    ]


