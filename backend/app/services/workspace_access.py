"""Authorization for the Collaboration Workspace. Reuses the existing auth
stack (app.security.get_current_user_obj / JWT) unchanged — this module only
adds workspace-membership + role checks on top of it, plus organization
scoping so a user can never even discover a workspace that belongs to a
different organization (404, not 403, to avoid leaking existence)."""
from __future__ import annotations

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, Workspace, WorkspaceMember
from app.security import get_current_user_obj

ROLE_RANK = {"viewer": 0, "member": 1, "admin": 2, "owner": 3}


def get_workspace_or_404(workspace_id: str, db: Session, organization_id: str | None) -> Workspace:
    ws = db.query(Workspace).filter(
        Workspace.id == workspace_id, Workspace.organization_id == organization_id,
    ).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return ws


def get_membership(db: Session, workspace_id: str, user_id: str) -> WorkspaceMember | None:
    return db.query(WorkspaceMember).filter(
        WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id,
    ).first()


class WorkspaceContext:
    """Bundles the resolved workspace + the caller's own membership row,
    so route handlers get both without a second query."""

    def __init__(self, workspace: Workspace, membership: WorkspaceMember, user: User):
        self.workspace = workspace
        self.membership = membership
        self.user = user


def require_workspace_role(min_role: str = "viewer"):
    """Dependency factory: 404s if the workspace doesn't exist (or belongs
    to another organization), 403s if the caller isn't a member or doesn't
    hold at least `min_role`. Every workspace-scoped endpoint should depend
    on this (directly, or transitively via a nested resource lookup) —
    there is no path to workspace data that skips it."""
    if min_role not in ROLE_RANK:
        raise ValueError(f"unknown workspace role: {min_role}")

    def _dep(
        workspace_id: str,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user_obj),
    ) -> WorkspaceContext:
        workspace = get_workspace_or_404(workspace_id, db, user.organization_id)
        membership = get_membership(db, workspace_id, user.id)
        if not membership:
            # Same response whether the workspace doesn't exist or the user
            # just isn't on it — don't leak which workspaces exist.
            raise HTTPException(status_code=403, detail="You are not a member of this workspace")
        if ROLE_RANK[membership.role] < ROLE_RANK[min_role]:
            raise HTTPException(
                status_code=403,
                detail=f"Requires at least '{min_role}' role in this workspace (you have '{membership.role}')",
            )
        return WorkspaceContext(workspace=workspace, membership=membership, user=user)

    return _dep
