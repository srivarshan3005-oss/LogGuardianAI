"""API surface for the Collaboration Workspace.

Reuses, and never reimplements:
- app.security.get_current_user_obj for authentication (unchanged).
- app.services.workspace_access for workspace membership/role authorization.
- app.models.AuditLog (via app.services.workspace_service) for activity +
  notifications — no separate table, same pattern as the Workflow Engine's
  notification feed.
- app.services.repository_diff for the actual diff behind a review.
- app.ai.orchestrator / app.services.multi_agent / app.services.repository_health /
  app.services.context_graph / app.services.semantic_search /
  app.services.incident_prediction for "Shared AI Analysis" — this router only
  authorizes the request and records that it happened; the analysis itself is
  always produced by the existing engine, never fabricated here.
"""
from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.ai import orchestrator
from app.database import get_db
from app.integrations import github
from app.models import (
    Discussion, DiscussionReply, Review, ReviewComment, User, Workspace, WorkspaceMember,
)
from app.routers.multi_agent import _persist_run, _run_out
from app.routers.repositories import _get_repo_or_404
from app.schemas import (
    DiscussionCreateRequest, DiscussionDetailOut, DiscussionOut, DiscussionReplyCreateRequest,
    DiscussionReplyOut, DiscussionReplyUpdateRequest, ReviewCommentCreateRequest, ReviewCommentOut,
    ReviewCreateRequest, ReviewDetailOut, ReviewOut, ReviewUpdateRequest, SharedAIAnalysisOut,
    SharedAIAnalysisRequest, WorkspaceActivityOut, WorkspaceCreateRequest, WorkspaceDashboardOut,
    WorkspaceDetailOut, WorkspaceMemberAddRequest, WorkspaceMemberOut, WorkspaceMemberRoleUpdateRequest,
    WorkspaceNotificationOut, WorkspaceOut, WorkspaceUpdateRequest,
)
from app.security import get_current_user_obj
from app.services import context_graph, incident_prediction, repository_diff, repository_health, semantic_search
from app.services.multi_agent import coordinator
from app.services.workspace_access import ROLE_RANK, WorkspaceContext, get_membership, require_workspace_role
from app.services.workspace_service import activity_feed, log_activity, member_count, open_discussions, open_reviews

router = APIRouter(prefix="/api/workspaces", tags=["collaboration-workspace"])
logger = logging.getLogger("logguardian.workspaces")


# --- output helpers ------------------------------------------------------------

def _username(db: Session, user_id: str | None) -> str:
    if not user_id:
        return ""
    u = db.query(User).filter(User.id == user_id).first()
    return u.username if u else ""


def _workspace_out(db: Session, ws: Workspace, user_id: str) -> WorkspaceOut:
    m = get_membership(db, ws.id, user_id)
    return WorkspaceOut(
        id=ws.id, name=ws.name, description=ws.description or "", repository_id=ws.repository_id,
        owner_user_id=ws.owner_user_id, my_role=m.role if m else "", member_count=member_count(db, ws.id),
        created_at=ws.created_at, updated_at=ws.updated_at,
    )


def _member_out(db: Session, m: WorkspaceMember) -> WorkspaceMemberOut:
    return WorkspaceMemberOut(
        id=m.id, user_id=m.user_id, username=_username(db, m.user_id), role=m.role, joined_at=m.joined_at,
    )


def _discussion_out(db: Session, d: Discussion) -> DiscussionOut:
    return DiscussionOut(
        id=d.id, workspace_id=d.workspace_id, repository_id=d.repository_id, title=d.title, body=d.body or "",
        file_path=d.file_path, symbol_id=d.symbol_id, created_by=d.created_by,
        created_by_username=_username(db, d.created_by), status=d.status,
        reply_count=db.query(DiscussionReply).filter(
            DiscussionReply.discussion_id == d.id, DiscussionReply.is_deleted.is_(False),
        ).count(),
        created_at=d.created_at, updated_at=d.updated_at,
    )


def _reply_out(db: Session, r: DiscussionReply) -> DiscussionReplyOut:
    return DiscussionReplyOut(
        id=r.id, discussion_id=r.discussion_id, author_id=r.author_id, author_username=_username(db, r.author_id),
        body="[deleted]" if r.is_deleted else r.body, is_deleted=r.is_deleted, created_at=r.created_at,
        edited_at=r.edited_at,
    )


def _review_out(db: Session, r: Review) -> ReviewOut:
    return ReviewOut(
        id=r.id, workspace_id=r.workspace_id, repository_id=r.repository_id, title=r.title,
        description=r.description or "", base_ref=r.base_ref, head_ref=r.head_ref, status=r.status,
        created_by=r.created_by, reviewer_id=r.reviewer_id,
        comment_count=db.query(ReviewComment).filter(ReviewComment.review_id == r.id).count(),
        created_at=r.created_at, updated_at=r.updated_at,
    )


def _comment_out(db: Session, c: ReviewComment) -> ReviewCommentOut:
    return ReviewCommentOut(
        id=c.id, review_id=c.review_id, author_id=c.author_id, author_username=_username(db, c.author_id),
        body=c.body, file_path=c.file_path, symbol_id=c.symbol_id, line_number=c.line_number,
        resolved=c.resolved, created_at=c.created_at, updated_at=c.updated_at,
    )


def _activity_out(row) -> WorkspaceActivityOut:
    return WorkspaceActivityOut(
        id=row.id, action=row.action, entity_type=row.entity_type, entity_id=row.entity_id,
        actor_user_id=row.actor_user_id, details=row.details or {}, created_at=row.created_at,
    )


# --- Workspace CRUD --------------------------------------------------------------

@router.post("", response_model=WorkspaceOut, status_code=201)
def create_workspace(payload: WorkspaceCreateRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user_obj)):
    if not payload.name.strip():
        raise HTTPException(status_code=422, detail="name must not be empty")
    if payload.repository_id:
        _get_repo_or_404(payload.repository_id, db, user.organization_id)  # 404s + org-scopes via existing repositories helper

    ws = Workspace(
        organization_id=user.organization_id, name=payload.name.strip(), description=payload.description or "",
        repository_id=payload.repository_id, owner_user_id=user.id,
    )
    db.add(ws)
    db.flush()
    db.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="owner"))
    db.commit()
    db.refresh(ws)
    log_activity(db, ws, "workspace_created", entity_type="workspace", entity_id=ws.id, actor_user_id=user.id)
    return _workspace_out(db, ws, user.id)


@router.get("", response_model=list[WorkspaceOut])
def list_workspaces(db: Session = Depends(get_db), user: User = Depends(get_current_user_obj)):
    """Only workspaces the caller is a member of — never all workspaces in
    the organization, so there is no path to discovering a workspace by
    listing."""
    my_workspace_ids = [
        m.workspace_id for m in db.query(WorkspaceMember).filter(WorkspaceMember.user_id == user.id).all()
    ]
    if not my_workspace_ids:
        return []
    rows = (
        db.query(Workspace)
        .filter(Workspace.id.in_(my_workspace_ids), Workspace.organization_id == user.organization_id)
        .order_by(Workspace.updated_at.desc())
        .all()
    )
    return [_workspace_out(db, w, user.id) for w in rows]


@router.get("/{workspace_id}", response_model=WorkspaceDetailOut)
def get_workspace(ctx: WorkspaceContext = Depends(require_workspace_role("viewer")), db: Session = Depends(get_db)):
    members = db.query(WorkspaceMember).filter(WorkspaceMember.workspace_id == ctx.workspace.id).all()
    base = _workspace_out(db, ctx.workspace, ctx.user.id)
    return WorkspaceDetailOut(**base.model_dump(), members=[_member_out(db, m) for m in members])


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
def update_workspace(
    payload: WorkspaceUpdateRequest, ctx: WorkspaceContext = Depends(require_workspace_role("admin")),
    db: Session = Depends(get_db),
):
    ws = ctx.workspace
    changed = {}
    if payload.name is not None:
        if not payload.name.strip():
            raise HTTPException(status_code=422, detail="name must not be empty")
        changed["name"] = payload.name.strip()
        ws.name = changed["name"]
    if payload.description is not None:
        changed["description"] = payload.description
        ws.description = payload.description
    if payload.repository_id is not None:
        if payload.repository_id:
            _get_repo_or_404(payload.repository_id, db, ctx.user.organization_id)
        changed["repository_id"] = payload.repository_id
        ws.repository_id = payload.repository_id or None
    db.commit()
    db.refresh(ws)
    if changed:
        log_activity(db, ws, "workspace_updated", entity_type="workspace", entity_id=ws.id,
                      actor_user_id=ctx.user.id, details={"changed": list(changed.keys())})
    return _workspace_out(db, ws, ctx.user.id)


@router.delete("/{workspace_id}", status_code=204)
def delete_workspace(ctx: WorkspaceContext = Depends(require_workspace_role("owner")), db: Session = Depends(get_db)):
    db.delete(ctx.workspace)
    db.commit()


# --- Member management -----------------------------------------------------------

@router.get("/{workspace_id}/members", response_model=list[WorkspaceMemberOut])
def list_members(ctx: WorkspaceContext = Depends(require_workspace_role("viewer")), db: Session = Depends(get_db)):
    rows = db.query(WorkspaceMember).filter(WorkspaceMember.workspace_id == ctx.workspace.id).all()
    return [_member_out(db, m) for m in rows]


@router.post("/{workspace_id}/members", response_model=WorkspaceMemberOut, status_code=201)
def add_member(
    payload: WorkspaceMemberAddRequest, ctx: WorkspaceContext = Depends(require_workspace_role("admin")),
    db: Session = Depends(get_db),
):
    if payload.role not in ROLE_RANK:
        raise HTTPException(status_code=422, detail=f"role must be one of {sorted(ROLE_RANK)}")
    if payload.role == "owner" and ctx.membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only an owner can add another owner")

    target = db.query(User).filter(
        User.username == payload.username, User.organization_id == ctx.user.organization_id,
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if get_membership(db, ctx.workspace.id, target.id):
        raise HTTPException(status_code=409, detail="User is already a member")

    m = WorkspaceMember(workspace_id=ctx.workspace.id, user_id=target.id, role=payload.role)
    db.add(m)
    db.commit()
    db.refresh(m)
    log_activity(db, ctx.workspace, "member_added", entity_type="workspace_member", entity_id=m.id,
                 actor_user_id=ctx.user.id, details={"user_id": target.id, "role": payload.role})
    return _member_out(db, m)


@router.patch("/{workspace_id}/members/{user_id}", response_model=WorkspaceMemberOut)
def update_member_role(
    user_id: str, payload: WorkspaceMemberRoleUpdateRequest,
    ctx: WorkspaceContext = Depends(require_workspace_role("admin")), db: Session = Depends(get_db),
):
    if payload.role not in ROLE_RANK:
        raise HTTPException(status_code=422, detail=f"role must be one of {sorted(ROLE_RANK)}")
    target_m = get_membership(db, ctx.workspace.id, user_id)
    if not target_m:
        raise HTTPException(status_code=404, detail="Member not found")
    # Only an owner may create/demote an owner, to prevent an admin from
    # promoting themselves (or anyone else) to owner.
    if "owner" in (payload.role, target_m.role) and ctx.membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only an owner can change owner status")
    if target_m.role == "owner" and payload.role != "owner":
        remaining_owners = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == ctx.workspace.id, WorkspaceMember.role == "owner",
            WorkspaceMember.id != target_m.id,
        ).count()
        if remaining_owners == 0:
            raise HTTPException(status_code=409, detail="Workspace must keep at least one owner")

    old_role = target_m.role
    target_m.role = payload.role
    db.commit()
    db.refresh(target_m)
    log_activity(db, ctx.workspace, "member_role_changed", entity_type="workspace_member", entity_id=target_m.id,
                 actor_user_id=ctx.user.id, details={"user_id": user_id, "from": old_role, "to": payload.role})
    return _member_out(db, target_m)


@router.delete("/{workspace_id}/members/{user_id}", status_code=204)
def remove_member(
    user_id: str, ctx: WorkspaceContext = Depends(require_workspace_role("admin")), db: Session = Depends(get_db),
):
    target_m = get_membership(db, ctx.workspace.id, user_id)
    if not target_m:
        raise HTTPException(status_code=404, detail="Member not found")
    if target_m.user_id != ctx.user.id and target_m.role == "owner" and ctx.membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only an owner can remove another owner")
    if target_m.role == "owner":
        remaining_owners = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == ctx.workspace.id, WorkspaceMember.role == "owner",
            WorkspaceMember.id != target_m.id,
        ).count()
        if remaining_owners == 0:
            raise HTTPException(status_code=409, detail="Workspace must keep at least one owner")
    db.delete(target_m)
    db.commit()
    log_activity(db, ctx.workspace, "member_removed", entity_type="workspace_member", entity_id=user_id,
                 actor_user_id=ctx.user.id, details={"user_id": user_id})


# --- Discussions -------------------------------------------------------------------

def _get_discussion_or_404(db: Session, workspace_id: str, discussion_id: str) -> Discussion:
    d = db.query(Discussion).filter(Discussion.id == discussion_id, Discussion.workspace_id == workspace_id).first()
    if not d:
        raise HTTPException(status_code=404, detail="Discussion not found")
    return d


@router.post("/{workspace_id}/discussions", response_model=DiscussionOut, status_code=201)
def create_discussion(
    payload: DiscussionCreateRequest, ctx: WorkspaceContext = Depends(require_workspace_role("member")),
    db: Session = Depends(get_db),
):
    if not payload.title.strip():
        raise HTTPException(status_code=422, detail="title must not be empty")
    d = Discussion(
        workspace_id=ctx.workspace.id, repository_id=ctx.workspace.repository_id, title=payload.title.strip(),
        body=payload.body or "", file_path=payload.file_path, symbol_id=payload.symbol_id,
        created_by=ctx.user.id, status="open",
    )
    db.add(d)
    db.commit()
    db.refresh(d)
    log_activity(db, ctx.workspace, "discussion_created", entity_type="discussion", entity_id=d.id,
                 actor_user_id=ctx.user.id, details={"title": d.title})
    return _discussion_out(db, d)


@router.get("/{workspace_id}/discussions", response_model=list[DiscussionOut])
def list_discussions(
    status: str | None = Query(default=None), ctx: WorkspaceContext = Depends(require_workspace_role("viewer")),
    db: Session = Depends(get_db),
):
    q = db.query(Discussion).filter(Discussion.workspace_id == ctx.workspace.id)
    if status:
        q = q.filter(Discussion.status == status)
    return [_discussion_out(db, d) for d in q.order_by(Discussion.updated_at.desc()).all()]


@router.get("/{workspace_id}/discussions/{discussion_id}", response_model=DiscussionDetailOut)
def get_discussion(
    discussion_id: str, ctx: WorkspaceContext = Depends(require_workspace_role("viewer")), db: Session = Depends(get_db),
):
    d = _get_discussion_or_404(db, ctx.workspace.id, discussion_id)
    base = _discussion_out(db, d)
    return DiscussionDetailOut(**base.model_dump(), replies=[_reply_out(db, r) for r in d.replies])


@router.post("/{workspace_id}/discussions/{discussion_id}/replies", response_model=DiscussionReplyOut, status_code=201)
def reply_to_discussion(
    discussion_id: str, payload: DiscussionReplyCreateRequest,
    ctx: WorkspaceContext = Depends(require_workspace_role("member")), db: Session = Depends(get_db),
):
    if not payload.body.strip():
        raise HTTPException(status_code=422, detail="body must not be empty")
    d = _get_discussion_or_404(db, ctx.workspace.id, discussion_id)
    r = DiscussionReply(discussion_id=d.id, author_id=ctx.user.id, body=payload.body)
    db.add(r)
    db.flush()  # r.created_at isn't populated until flush — needed below and by _reply_out
    d.updated_at = r.created_at
    db.commit()
    db.refresh(r)
    log_activity(db, ctx.workspace, "discussion_reply_created", entity_type="discussion_reply", entity_id=r.id,
                 actor_user_id=ctx.user.id, details={"discussion_id": d.id})
    return _reply_out(db, r)


@router.patch("/{workspace_id}/discussions/{discussion_id}/replies/{reply_id}", response_model=DiscussionReplyOut)
def edit_reply(
    discussion_id: str, reply_id: str, payload: DiscussionReplyUpdateRequest,
    ctx: WorkspaceContext = Depends(require_workspace_role("member")), db: Session = Depends(get_db),
):
    _get_discussion_or_404(db, ctx.workspace.id, discussion_id)
    r = db.query(DiscussionReply).filter(
        DiscussionReply.id == reply_id, DiscussionReply.discussion_id == discussion_id,
    ).first()
    if not r or r.is_deleted:
        raise HTTPException(status_code=404, detail="Reply not found")
    if r.author_id != ctx.user.id:
        raise HTTPException(status_code=403, detail="You can only edit your own message")
    if not payload.body.strip():
        raise HTTPException(status_code=422, detail="body must not be empty")
    r.body = payload.body
    r.edited_at = datetime.utcnow()
    db.commit()
    db.refresh(r)
    return _reply_out(db, r)


@router.delete("/{workspace_id}/discussions/{discussion_id}/replies/{reply_id}", status_code=204)
def delete_reply(
    discussion_id: str, reply_id: str, ctx: WorkspaceContext = Depends(require_workspace_role("member")),
    db: Session = Depends(get_db),
):
    _get_discussion_or_404(db, ctx.workspace.id, discussion_id)
    r = db.query(DiscussionReply).filter(
        DiscussionReply.id == reply_id, DiscussionReply.discussion_id == discussion_id,
    ).first()
    if not r or r.is_deleted:
        raise HTTPException(status_code=404, detail="Reply not found")
    if r.author_id != ctx.user.id and ctx.membership.role not in ("admin", "owner"):
        raise HTTPException(status_code=403, detail="You can only delete your own message")
    r.is_deleted = True
    db.commit()


@router.post("/{workspace_id}/discussions/{discussion_id}/resolve", response_model=DiscussionOut)
def resolve_discussion(
    discussion_id: str, ctx: WorkspaceContext = Depends(require_workspace_role("member")), db: Session = Depends(get_db),
):
    d = _get_discussion_or_404(db, ctx.workspace.id, discussion_id)
    d.status = "resolved"
    db.commit()
    db.refresh(d)
    log_activity(db, ctx.workspace, "discussion_resolved", entity_type="discussion", entity_id=d.id, actor_user_id=ctx.user.id)
    return _discussion_out(db, d)


@router.post("/{workspace_id}/discussions/{discussion_id}/reopen", response_model=DiscussionOut)
def reopen_discussion(
    discussion_id: str, ctx: WorkspaceContext = Depends(require_workspace_role("member")), db: Session = Depends(get_db),
):
    d = _get_discussion_or_404(db, ctx.workspace.id, discussion_id)
    d.status = "open"
    db.commit()
    db.refresh(d)
    log_activity(db, ctx.workspace, "discussion_reopened", entity_type="discussion", entity_id=d.id, actor_user_id=ctx.user.id)
    return _discussion_out(db, d)


# --- Code Review (reuses the existing Repository Diff Engine) -----------------------

def _get_review_or_404(db: Session, workspace_id: str, review_id: str) -> Review:
    r = db.query(Review).filter(Review.id == review_id, Review.workspace_id == workspace_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Review not found")
    return r


@router.post("/{workspace_id}/reviews", response_model=ReviewOut, status_code=201)
def create_review(
    payload: ReviewCreateRequest, ctx: WorkspaceContext = Depends(require_workspace_role("member")),
    db: Session = Depends(get_db),
):
    if not ctx.workspace.repository_id:
        raise HTTPException(status_code=422, detail="Workspace has no associated repository")
    if not payload.title.strip() or not payload.base_ref.strip() or not payload.head_ref.strip():
        raise HTTPException(status_code=422, detail="title, base_ref, and head_ref are required")
    if payload.reviewer_id and not get_membership(db, ctx.workspace.id, payload.reviewer_id):
        raise HTTPException(status_code=422, detail="reviewer_id must be a workspace member")

    r = Review(
        workspace_id=ctx.workspace.id, repository_id=ctx.workspace.repository_id, title=payload.title.strip(),
        description=payload.description or "", base_ref=payload.base_ref.strip(), head_ref=payload.head_ref.strip(),
        status="open", created_by=ctx.user.id, reviewer_id=payload.reviewer_id,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    log_activity(db, ctx.workspace, "review_created", entity_type="review", entity_id=r.id, actor_user_id=ctx.user.id,
                 details={"title": r.title, "base_ref": r.base_ref, "head_ref": r.head_ref})
    if payload.reviewer_id:
        log_activity(db, ctx.workspace, "review_assigned", entity_type="review", entity_id=r.id,
                     actor_user_id=ctx.user.id, details={"reviewer_id": payload.reviewer_id})
    return _review_out(db, r)


@router.get("/{workspace_id}/reviews", response_model=list[ReviewOut])
def list_reviews(
    status: str | None = Query(default=None), ctx: WorkspaceContext = Depends(require_workspace_role("viewer")),
    db: Session = Depends(get_db),
):
    q = db.query(Review).filter(Review.workspace_id == ctx.workspace.id)
    if status:
        q = q.filter(Review.status == status)
    return [_review_out(db, r) for r in q.order_by(Review.updated_at.desc()).all()]


@router.get("/{workspace_id}/reviews/{review_id}", response_model=ReviewDetailOut)
def get_review(
    review_id: str, ctx: WorkspaceContext = Depends(require_workspace_role("viewer")), db: Session = Depends(get_db),
):
    r = _get_review_or_404(db, ctx.workspace.id, review_id)
    base = _review_out(db, r)
    return ReviewDetailOut(**base.model_dump(), comments=[_comment_out(db, c) for c in r.comments])


@router.get("/{workspace_id}/reviews/{review_id}/diff")
async def get_review_diff(
    review_id: str, deep_limit: int = Query(repository_diff.DEFAULT_DEEP_LIMIT, ge=1, le=repository_diff.MAX_DEEP_LIMIT),
    ctx: WorkspaceContext = Depends(require_workspace_role("viewer")), db: Session = Depends(get_db),
):
    """The review's file/symbol/dependency/call-graph diff — computed
    entirely by the existing Repository Diff Engine (app.services.repository_diff),
    not reimplemented here."""
    r = _get_review_or_404(db, ctx.workspace.id, review_id)
    repo = _get_repo_or_404(r.repository_id, db, ctx.user.organization_id)
    try:
        return await repository_diff.compare(repo, r.base_ref, r.head_ref, deep_limit=deep_limit)
    except github.GitHubError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.patch("/{workspace_id}/reviews/{review_id}", response_model=ReviewOut)
def update_review(
    review_id: str, payload: ReviewUpdateRequest, ctx: WorkspaceContext = Depends(require_workspace_role("member")),
    db: Session = Depends(get_db),
):
    r = _get_review_or_404(db, ctx.workspace.id, review_id)
    valid_statuses = {"open", "changes_requested", "approved", "merged", "closed"}
    if payload.status is not None:
        if payload.status not in valid_statuses:
            raise HTTPException(status_code=422, detail=f"status must be one of {sorted(valid_statuses)}")
        r.status = payload.status
    if payload.reviewer_id is not None:
        if payload.reviewer_id and not get_membership(db, ctx.workspace.id, payload.reviewer_id):
            raise HTTPException(status_code=422, detail="reviewer_id must be a workspace member")
        r.reviewer_id = payload.reviewer_id or None
        log_activity(db, ctx.workspace, "review_assigned", entity_type="review", entity_id=r.id,
                     actor_user_id=ctx.user.id, details={"reviewer_id": r.reviewer_id})
    if payload.title is not None:
        r.title = payload.title
    if payload.description is not None:
        r.description = payload.description
    db.commit()
    db.refresh(r)
    if payload.status is not None:
        log_activity(db, ctx.workspace, "review_updated", entity_type="review", entity_id=r.id,
                     actor_user_id=ctx.user.id, details={"status": r.status})
        if r.status in ("approved", "merged", "closed"):
            log_activity(db, ctx.workspace, "review_resolved", entity_type="review", entity_id=r.id,
                         actor_user_id=ctx.user.id, details={"status": r.status})
    return _review_out(db, r)


@router.post("/{workspace_id}/reviews/{review_id}/comments", response_model=ReviewCommentOut, status_code=201)
def add_review_comment(
    review_id: str, payload: ReviewCommentCreateRequest, ctx: WorkspaceContext = Depends(require_workspace_role("member")),
    db: Session = Depends(get_db),
):
    if not payload.body.strip():
        raise HTTPException(status_code=422, detail="body must not be empty")
    r = _get_review_or_404(db, ctx.workspace.id, review_id)
    c = ReviewComment(
        review_id=r.id, author_id=ctx.user.id, body=payload.body, file_path=payload.file_path,
        symbol_id=payload.symbol_id, line_number=payload.line_number,
    )
    db.add(c)
    db.flush()  # c.created_at isn't populated until flush
    r.updated_at = c.created_at
    db.commit()
    db.refresh(c)
    log_activity(db, ctx.workspace, "review_comment_created", entity_type="review_comment", entity_id=c.id,
                 actor_user_id=ctx.user.id, details={"review_id": r.id, "file_path": payload.file_path})
    return _comment_out(db, c)


@router.post("/{workspace_id}/reviews/{review_id}/comments/{comment_id}/resolve", response_model=ReviewCommentOut)
def resolve_review_comment(
    review_id: str, comment_id: str, ctx: WorkspaceContext = Depends(require_workspace_role("member")),
    db: Session = Depends(get_db),
):
    _get_review_or_404(db, ctx.workspace.id, review_id)
    c = db.query(ReviewComment).filter(ReviewComment.id == comment_id, ReviewComment.review_id == review_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Comment not found")
    c.resolved = True
    db.commit()
    db.refresh(c)
    return _comment_out(db, c)


# --- Activity timeline + notifications ----------------------------------------------

@router.get("/{workspace_id}/activity", response_model=list[WorkspaceActivityOut])
def get_activity(
    limit: int = Query(default=50, le=200), ctx: WorkspaceContext = Depends(require_workspace_role("viewer")),
    db: Session = Depends(get_db),
):
    return [_activity_out(a) for a in activity_feed(db, ctx.workspace.id, limit=limit)]


@router.get("/{workspace_id}/notifications", response_model=list[WorkspaceNotificationOut])
def get_notifications(
    limit: int = Query(default=50, le=200), ctx: WorkspaceContext = Depends(require_workspace_role("viewer")),
    db: Session = Depends(get_db),
):
    rows = activity_feed(db, ctx.workspace.id, limit=limit, notifications_only=True)
    return [WorkspaceNotificationOut(**_activity_out(a).model_dump()) for a in rows]


# --- Shared AI analysis (delegates to existing engines) ------------------------------

@router.post("/{workspace_id}/ai-analysis", response_model=SharedAIAnalysisOut)
async def request_shared_ai_analysis(
    payload: SharedAIAnalysisRequest, ctx: WorkspaceContext = Depends(require_workspace_role("member")),
    db: Session = Depends(get_db),
):
    """Runs one of the existing AI/analysis engines against the workspace's
    associated repository and logs the request to the workspace activity
    feed. The analysis itself always comes from the real engine named by
    `kind` — this endpoint never generates or fabricates findings."""
    if not ctx.workspace.repository_id:
        raise HTTPException(status_code=422, detail="Workspace has no associated repository")
    repo = _get_repo_or_404(ctx.workspace.repository_id, db, ctx.user.organization_id)

    if payload.kind == "assistant":
        if not payload.question or not payload.question.strip():
            raise HTTPException(status_code=422, detail="question is required for kind=assistant")
        result = await orchestrator.ask_repository_assistant(
            db, repo, payload.question, path=payload.path,
            organization_id=ctx.user.organization_id, actor_user_id=ctx.user.id,
        )
        result_dict = result.model_dump() if hasattr(result, "model_dump") else dict(result)
    elif payload.kind == "multi_agent":
        if not payload.question or not payload.question.strip():
            raise HTTPException(status_code=422, detail="question is required for kind=multi_agent")
        coordinator_result = await coordinator.run(db, repo, payload.question)
        run = _persist_run(
            db, repo.id, payload.question, coordinator_result,
            organization_id=ctx.user.organization_id, actor_user_id=ctx.user.id,
        )
        result_dict = _run_out(run).model_dump()
    elif payload.kind == "health":
        result_dict = repository_health.build_health_dashboard(db, repo.id)
        result_dict = result_dict if isinstance(result_dict, dict) else result_dict.model_dump()
    elif payload.kind == "incident_prediction":
        result_dict = incident_prediction.build_prediction_dashboard(db, repo.id)
        result_dict = result_dict if isinstance(result_dict, dict) else result_dict.model_dump()
    elif payload.kind == "context_graph":
        result_dict = context_graph.graph_overview(db, repo.id, max_nodes=300)
        result_dict = result_dict if isinstance(result_dict, dict) else result_dict.model_dump()
    elif payload.kind == "semantic_search":
        if not payload.query or not payload.query.strip():
            raise HTTPException(status_code=422, detail="query is required for kind=semantic_search")
        results = semantic_search.semantic_search(db, [repo.id], payload.query, limit=20)
        result_dict = {"results": [r.model_dump() if hasattr(r, "model_dump") else r for r in results]}
    else:
        raise HTTPException(
            status_code=422,
            detail="kind must be one of: assistant, multi_agent, health, incident_prediction, context_graph, semantic_search",
        )

    activity = log_activity(
        db, ctx.workspace, "ai_analysis_completed", entity_type="ai_analysis", entity_id=repo.id,
        actor_user_id=ctx.user.id, details={"kind": payload.kind, "repository_id": repo.id},
    )
    return SharedAIAnalysisOut(kind=payload.kind, repository_id=repo.id, result=result_dict, activity_id=activity.id)


# --- Workspace dashboard -------------------------------------------------------------

@router.get("/{workspace_id}/dashboard", response_model=WorkspaceDashboardOut)
def workspace_dashboard(ctx: WorkspaceContext = Depends(require_workspace_role("viewer")), db: Session = Depends(get_db)):
    members = db.query(WorkspaceMember).filter(WorkspaceMember.workspace_id == ctx.workspace.id).all()

    health = None
    predictions = None
    if ctx.workspace.repository_id:
        try:
            h = repository_health.build_health_dashboard(db, ctx.workspace.repository_id)
            health = h if isinstance(h, dict) else h.model_dump()
        except Exception:
            logger.exception(
                "workspace dashboard: repository_health.build_health_dashboard failed for repo %s (workspace %s)",
                ctx.workspace.repository_id, ctx.workspace.id,
            )
            health = None
        try:
            p = incident_prediction.build_prediction_dashboard(db, ctx.workspace.repository_id)
            predictions = p if isinstance(p, dict) else p.model_dump()
        except Exception:
            logger.exception(
                "workspace dashboard: incident_prediction.build_prediction_dashboard failed for repo %s (workspace %s)",
                ctx.workspace.repository_id, ctx.workspace.id,
            )
            predictions = None

    recent = activity_feed(db, ctx.workspace.id, limit=25)
    ai_recent = [a for a in recent if a.action == "workspace.ai_analysis_completed"][:10]

    return WorkspaceDashboardOut(
        workspace=_workspace_out(db, ctx.workspace, ctx.user.id),
        members=[_member_out(db, m) for m in members],
        recent_activity=[_activity_out(a) for a in recent],
        open_discussions=[_discussion_out(db, d) for d in open_discussions(db, ctx.workspace.id)],
        open_reviews=[_review_out(db, r) for r in open_reviews(db, ctx.workspace.id)],
        recent_ai_activity=[_activity_out(a) for a in ai_recent],
        repository_health=health,
        incident_predictions=predictions,
        notifications=[
            WorkspaceNotificationOut(**_activity_out(a).model_dump())
            for a in activity_feed(db, ctx.workspace.id, limit=25, notifications_only=True)
        ],
    )
