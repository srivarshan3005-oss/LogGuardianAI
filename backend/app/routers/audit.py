from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog
from app.schemas import AuditLogOut
from app.security import require_admin_obj

router = APIRouter(prefix="/api/audit-log", tags=["audit"])

MAX_LIMIT = 1000


@router.get("", response_model=list[AuditLogOut])
def list_audit_log(
    action: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    actor_user_id: str | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    limit: int = Query(default=100, gt=0, le=MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    admin=Depends(require_admin_obj),
):
    """Admin-only, and scoped to the admin's own organization — matching
    every other org-scoped router in the app (repositories, workflows,
    workspaces, ...). An admin in one tenant must never be able to read
    another tenant's audit trail."""
    q = db.query(AuditLog).filter(AuditLog.organization_id == admin.organization_id)
    if action:
        q = q.filter(AuditLog.action == action)
    if entity_type:
        q = q.filter(AuditLog.entity_type == entity_type)
    if actor_user_id:
        q = q.filter(AuditLog.actor_user_id == actor_user_id)
    if start_date:
        q = q.filter(AuditLog.created_at >= start_date)
    if end_date:
        q = q.filter(AuditLog.created_at <= end_date)
    return q.order_by(AuditLog.created_at.desc()).offset(offset).limit(limit).all()


@router.get("/actions", response_model=list[str])
def list_audit_actions(db: Session = Depends(get_db), admin=Depends(require_admin_obj)):
    """Distinct action names seen for this org so far — lets the frontend
    build a filter dropdown without hardcoding the app's growing set of
    action names (auth.*, admin.*, workflow.*, workspace.*, ai.request)."""
    rows = (
        db.query(AuditLog.action)
        .filter(AuditLog.organization_id == admin.organization_id)
        .distinct()
        .order_by(AuditLog.action)
        .all()
    )
    return [r[0] for r in rows]
