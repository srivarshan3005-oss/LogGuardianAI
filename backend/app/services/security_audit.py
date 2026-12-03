"""
Writes AuditLog rows for security-relevant events outside the AI request
path: login attempts (success and failure), registration, password changes,
password reset flow, and admin actions.

The AuditLog model's own docstring calls this out explicitly — AI requests
and write actions have been audited since Phase 1, but "full security-event
coverage (login attempts, admin actions, etc.)" was left for Phase 4. This
module is that coverage, following the same shape as
app/ai/governance/audit.py::record_ai_request (one small helper, one commit,
one AuditLog row) so audit writers stay consistent across the app.

Action names use an "auth." / "admin." prefix, mirroring how "workflow." and
"workspace." are already used to namespace AuditLog.action without needing a
separate table per feature.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AuditLog


def _write(
    db: Session,
    *,
    organization_id: str | None,
    actor_user_id: str | None,
    action: str,
    entity_type: str | None,
    entity_id: str | None,
    details: dict,
) -> AuditLog:
    entry = AuditLog(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
    )
    db.add(entry)
    db.commit()
    return entry


def record_login_success(db: Session, *, user) -> AuditLog:
    return _write(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action="auth.login_success",
        entity_type="user",
        entity_id=user.id,
        details={"username": user.username},
    )


def record_login_failed(db: Session, *, username: str, user=None) -> AuditLog:
    """`user` is passed when the username matched a real account but the
    password didn't, so the failure can still be tied to that account (and
    its organization) for brute-force monitoring — never for anything
    user-facing, since /login itself never reveals whether the account
    exists."""
    return _write(
        db,
        organization_id=user.organization_id if user else None,
        actor_user_id=user.id if user else None,
        action="auth.login_failed",
        entity_type="user",
        entity_id=user.id if user else None,
        details={"username": username},
    )


def record_register(db: Session, *, user) -> AuditLog:
    return _write(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action="auth.register",
        entity_type="user",
        entity_id=user.id,
        details={"username": user.username},
    )


def record_password_changed(db: Session, *, user) -> AuditLog:
    return _write(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action="auth.password_changed",
        entity_type="user",
        entity_id=user.id,
        details={"username": user.username},
    )


def record_password_reset_requested(db: Session, *, user) -> AuditLog:
    return _write(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action="auth.password_reset_requested",
        entity_type="user",
        entity_id=user.id,
        details={"username": user.username},
    )


def record_password_reset_completed(db: Session, *, user) -> AuditLog:
    return _write(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action="auth.password_reset_completed",
        entity_type="user",
        entity_id=user.id,
        details={"username": user.username},
    )


def record_admin_action(
    db: Session, *, user, action: str, entity_type: str | None = None,
    entity_id: str | None = None, details: dict | None = None,
) -> AuditLog:
    """Generic admin-action writer — `action` should already carry the
    'admin.' prefix (e.g. 'admin.incidents_rebuilt')."""
    return _write(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
    )


def record_file_event(db: Session, *, user, action: str, entity_id: str | None, details: dict) -> AuditLog:
    """Upload / delete / download of a chat attachment (action: "file.upload",
    "file.reject", "file.delete", "file.download"). `details` carries metadata
    only (filename, kind, size, reason) — never file content."""
    return _write(db, organization_id=user.organization_id, actor_user_id=user.id, action=action,
                  entity_type="chat_attachment", entity_id=entity_id, details=details)
