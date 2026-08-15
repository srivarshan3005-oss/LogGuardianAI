"""API surface for the Repository Diff Engine (see app/services/repository_diff.py)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.integrations import github
from app.routers.repositories import _get_repo_or_404
from app.schemas import BranchOut, CommitRefOut, RepositoryDiffOut
from app.security import get_current_user_obj
from app.services import repository_diff

router = APIRouter(prefix="/api/repositories", tags=["repository-diff"])


@router.get("/{repo_id}/diff/branches", response_model=list[BranchOut])
async def diff_branches(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Branches available to pick as a diff base/head — powers the branch selector."""
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    try:
        return await repository_diff.list_branches(repo)
    except github.GitHubError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/{repo_id}/diff/commits", response_model=list[CommitRefOut])
async def diff_commits(
    repo_id: str, branch: str | None = Query(None, description="Defaults to the repository's default branch"),
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Recent commits on a branch — powers the commit selector."""
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    try:
        return await repository_diff.list_recent_commits(repo, branch)
    except github.GitHubError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/{repo_id}/diff", response_model=RepositoryDiffOut)
async def diff_repository(
    repo_id: str,
    base: str = Query(..., description="Base ref: branch name, tag, or commit SHA"),
    head: str = Query(..., description="Head ref: branch name, tag, or commit SHA"),
    deep_limit: int = Query(repository_diff.DEFAULT_DEEP_LIMIT, ge=1, le=repository_diff.MAX_DEEP_LIMIT,
                             description="Max number of changed files to content-diff (symbols/deps/calls/semantic)"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    """
    Full repository diff between two refs — covers comparing commits,
    branches, or any two snapshots-in-time of the repo (a "snapshot" is
    just its state at a given ref). File-level changes come straight from
    GitHub's compare API; symbol/dependency/call/semantic diffing and the
    API-impact + AI change summary are computed on top of that for up to
    `deep_limit` changed files.
    """
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    if not base.strip() or not head.strip():
        raise HTTPException(status_code=422, detail="base and head must both be non-empty refs")
    try:
        return await repository_diff.compare(repo, base.strip(), head.strip(), deep_limit=deep_limit)
    except github.GitHubError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
