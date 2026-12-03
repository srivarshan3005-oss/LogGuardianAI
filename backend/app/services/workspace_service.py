"""Collaboration Workspace support: activity/notification feed (built on the
existing AuditLog table — same "no separate notifications table" pattern the
Workflow Automation Engine already established, see
app/routers/workflows.py::workflow_notifications) and dashboard aggregation
over existing services (Repository Health, Incident Prediction) so the
dashboard never re-derives data those services already own."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AuditLog, Discussion, Review, Workspace, WorkspaceMember

ACTIVITY_PREFIX = "workspace."

# Actions that represent a "notification-worthy" event, as opposed to
# read-only browsing. Kept as a subset of everything logged under
# ACTIVITY_PREFIX so the activity timeline (everything) and the
# notification feed (this subset) both read from the same rows.
NOTIFICATION_ACTIONS = {
    "workspace.member_added",
    "workspace.member_removed",
    "workspace.discussion_created",
    "workspace.discussion_reply_created",
    "workspace.discussion_mention",
    "workspace.review_created",
    "workspace.review_assigned",
    "workspace.review_comment_created",
    "workspace.review_resolved",
    "workspace.ai_analysis_completed",
    "workspace.workflow_result",
    "workspace.incident_detected",
}


def log_activity(
    db: Session, workspace: Workspace, action: str, *,
    entity_type: str | None = None, entity_id: str | None = None,
    actor_user_id: str | None = None, details: dict | None = None, commit: bool = True,
) -> AuditLog:
    """Writes one workspace event to the existing AuditLog table. Action
    names are always prefixed 'workspace.' so they can be filtered without
    colliding with the app's other AuditLog writers (auth, workflows, AI
    governance, ...). `entity_id` is the workspace id itself for
    workspace-level events, or the discussion/review/member id for
    finer-grained events — `details` carries the workspace_id either way so
    every row can always be filtered back to its workspace."""
    full_action = action if action.startswith(ACTIVITY_PREFIX) else f"{ACTIVITY_PREFIX}{action}"
    payload = dict(details or {})
    payload.setdefault("workspace_id", workspace.id)
    entry = AuditLog(
        organization_id=workspace.organization_id,
        actor_user_id=actor_user_id,
        action=full_action,
        entity_type=entity_type,
        entity_id=entity_id or workspace.id,
        details=payload,
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    return entry


def activity_feed(db: Session, workspace_id: str, *, limit: int = 50, notifications_only: bool = False) -> list[AuditLog]:
    q = db.query(AuditLog).filter(
        AuditLog.action.like(f"{ACTIVITY_PREFIX}%"),
        AuditLog.details["workspace_id"].astext == workspace_id,
    )
    if notifications_only:
        q = q.filter(AuditLog.action.in_(NOTIFICATION_ACTIONS))
    return q.order_by(AuditLog.created_at.desc()).limit(limit).all()


def member_count(db: Session, workspace_id: str) -> int:
    return db.query(WorkspaceMember).filter(WorkspaceMember.workspace_id == workspace_id).count()


def open_discussions(db: Session, workspace_id: str, limit: int = 10) -> list[Discussion]:
    return (
        db.query(Discussion)
        .filter(Discussion.workspace_id == workspace_id, Discussion.status == "open")
        .order_by(Discussion.updated_at.desc())
        .limit(limit)
        .all()
    )


def open_reviews(db: Session, workspace_id: str, limit: int = 10) -> list[Review]:
    return (
        db.query(Review)
        .filter(Review.workspace_id == workspace_id, Review.status.in_(["open", "changes_requested"]))
        .order_by(Review.updated_at.desc())
        .limit(limit)
        .all()
    )
