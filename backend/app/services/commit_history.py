"""
File History & Commit Analysis (Phase 2 cont.). Commit data comes from
GitHub's per-path commits endpoint (read-only, same public-repo-only
constraint as the rest of Phase 2's GitHub integration) and is cached in
`file_commits` so hotspot/contributor views don't re-hit the GitHub API
(and its unauthenticated 60 req/hr limit) on every page load.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from sqlalchemy.orm import Session

from app.integrations import github
from app.models import CodeFile, FileCommit, Repository


async def sync_file_history(db: Session, repo: Repository, path: str) -> list[FileCommit]:
    """Fetches (and caches) commit history for one file path. Replaces any
    previously cached rows for that path so re-syncing reflects new commits."""
    commits = await github.fetch_file_commits(repo.owner, repo.name, path, repo.default_branch)

    db.query(FileCommit).filter(FileCommit.repository_id == repo.id, FileCommit.path == path).delete()
    rows = []
    for c in commits:
        committed_at = None
        if c.get("committed_at"):
            try:
                committed_at = datetime.fromisoformat(c["committed_at"].replace("Z", "+00:00")).replace(tzinfo=None)
            except ValueError:
                committed_at = None
        row = FileCommit(
            repository_id=repo.id, path=path, sha=c["sha"],
            author_name=c["author_name"], author_email=c["author_email"],
            message=c["message"], committed_at=committed_at,
        )
        db.add(row)
        rows.append(row)
    db.commit()
    for row in rows:
        db.refresh(row)
    return rows


def get_cached_history(db: Session, repository_id: str, path: str) -> list[FileCommit]:
    return (
        db.query(FileCommit)
        .filter(FileCommit.repository_id == repository_id, FileCommit.path == path)
        .order_by(FileCommit.committed_at.desc().nullslast())
        .all()
    )


async def bulk_sync_commit_history(db: Session, repo: Repository, limit: int = github.MAX_FILES_PER_COMMIT_SYNC) -> int:
    """Syncs commit history for up to `limit` indexed files (largest files
    first, as a proxy for "most likely to matter"), for hotspot/contributor
    analysis. Bounded for the same reason repository sync itself is bounded
    — no background job queue in this phase, so this must complete within a
    normal request timeout. Files that already have cached history within
    this call are skipped only across files, not re-fetched per file twice."""
    files = (
        db.query(CodeFile)
        .filter(CodeFile.repository_id == repo.id)
        .order_by(CodeFile.lines_of_code.desc())
        .limit(limit)
        .all()
    )
    synced = 0
    for f in files:
        try:
            await sync_file_history(db, repo, f.path)
            synced += 1
        except github.GitHubError:
            continue  # skip files GitHub errors on (rate limit, deleted path, etc.) — don't fail the whole batch
    return synced


def commit_hotspots(db: Session, repository_id: str, limit: int = 20) -> list[dict]:
    """Most frequently modified indexed files, based on cached commit history."""
    rows = db.query(FileCommit.path, FileCommit.committed_at).filter(
        FileCommit.repository_id == repository_id
    ).all()
    counts: dict[str, int] = defaultdict(int)
    last_seen: dict[str, datetime] = {}
    for path, committed_at in rows:
        counts[path] += 1
        if committed_at and (path not in last_seen or committed_at > last_seen[path]):
            last_seen[path] = committed_at

    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    return [
        {"path": path, "commit_count": count, "last_modified": last_seen.get(path)}
        for path, count in ranked
    ]


def recently_changed(db: Session, repository_id: str, limit: int = 20) -> list[dict]:
    rows = (
        db.query(FileCommit)
        .filter(FileCommit.repository_id == repository_id, FileCommit.committed_at.isnot(None))
        .order_by(FileCommit.committed_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {"path": r.path, "sha": r.sha, "author_name": r.author_name,
         "message": r.message, "committed_at": r.committed_at}
        for r in rows
    ]


def contributor_stats(db: Session, repository_id: str, limit: int = 20) -> list[dict]:
    rows = db.query(FileCommit.author_name, FileCommit.author_email, FileCommit.path,
                     FileCommit.committed_at).filter(FileCommit.repository_id == repository_id).all()
    stats: dict[str, dict] = {}
    for author_name, author_email, path, committed_at in rows:
        key = author_email or author_name
        entry = stats.setdefault(key, {
            "author_name": author_name, "author_email": author_email,
            "commit_count": 0, "files": set(), "last_commit_at": None,
        })
        entry["commit_count"] += 1
        entry["files"].add(path)
        if committed_at and (entry["last_commit_at"] is None or committed_at > entry["last_commit_at"]):
            entry["last_commit_at"] = committed_at

    out = []
    for entry in stats.values():
        out.append({
            "author_name": entry["author_name"],
            "author_email": entry["author_email"],
            "commit_count": entry["commit_count"],
            "files_touched": len(entry["files"]),
            "last_commit_at": entry["last_commit_at"],
        })
    out.sort(key=lambda e: e["commit_count"], reverse=True)
    return out[:limit]
