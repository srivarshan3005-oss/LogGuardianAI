"""
Repository indexing logic for Phase 2. Bounded, synchronous-per-request
sync (see MAX_FILES_PER_SYNC/MAX_FILE_CONTENT_BYTES in
app/integrations/github.py) — a real background job queue is Phase 4/9
infrastructure this doesn't yet have; for repos within the bound this
completes well within a normal request timeout, which is verified by the
live test in tests/test_repositories.py.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.integrations import github
from app.models import CodeFile, Repository, Symbol
from app.services.call_graph_builder import build_call_graph
from app.services.dependency_graph_builder import build_dependency_graph
from app.services.symbol_extractor import extract_symbols


def _reindex_symbols(db: Session, file: CodeFile) -> None:
    db.query(Symbol).filter(Symbol.file_id == file.id).delete()
    if not file.content:
        return
    for sym in extract_symbols(file.language, file.content):
        db.add(Symbol(
            file_id=file.id, repository_id=file.repository_id,
            name=sym["name"], kind=sym["kind"],
            line_number=sym["line_number"], signature=sym["signature"],
        ))


async def sync_repository(db: Session, repo: Repository) -> Repository:
    repo.last_sync_status = "syncing"
    db.add(repo)
    db.commit()

    try:
        tree = await github.fetch_file_tree(repo.owner, repo.name, repo.default_branch)
    except github.GitHubError as exc:
        repo.last_sync_status = "error"
        repo.last_sync_error = str(exc)
        db.add(repo)
        db.commit()
        db.refresh(repo)
        return repo

    tree = tree[: github.MAX_FILES_PER_SYNC]

    existing_by_path = {f.path: f for f in db.query(CodeFile).filter(CodeFile.repository_id == repo.id).all()}
    seen_paths = set()

    for item in tree:
        path = item["path"]
        sha = item.get("sha", "")
        size = item.get("size", 0)
        seen_paths.add(path)

        existing = existing_by_path.get(path)
        if existing and existing.sha == sha:
            continue  # unchanged since last sync — skip re-fetching content

        content = None
        if github.is_text_file(path) and size <= github.MAX_FILE_CONTENT_BYTES:
            content = await github.fetch_file_content(repo.owner, repo.name, sha)
        loc = content.count("\n") + 1 if content else 0

        if existing:
            existing.sha = sha
            existing.size_bytes = size
            existing.language = github.detect_language(path)
            existing.content = content
            existing.lines_of_code = loc
            existing.indexed_at = datetime.utcnow()
            db.add(existing)
            db.flush()
            _reindex_symbols(db, existing)
        else:
            new_file = CodeFile(
                repository_id=repo.id, path=path, sha=sha, size_bytes=size,
                language=github.detect_language(path), content=content, lines_of_code=loc,
            )
            db.add(new_file)
            db.flush()
            _reindex_symbols(db, new_file)

    # Remove files that no longer exist in the tree (renamed/deleted since last sync).
    for path, f in existing_by_path.items():
        if path not in seen_paths:
            db.delete(f)

    db.flush()
    # Repo-wide passes that need the full, up-to-date file/symbol table —
    # run after every file in the tree has been (re)indexed above.
    build_dependency_graph(db, repo.id)
    build_call_graph(db, repo.id)

    repo.file_count = len(seen_paths)
    repo.last_sync_status = "ok"
    repo.last_sync_error = ""
    repo.last_synced_at = datetime.utcnow()
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return repo
