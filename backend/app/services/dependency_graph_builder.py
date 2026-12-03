"""Builds the file-level dependency graph (import/include/using edges) for
a repository. See dependency_parser.py for the extraction/resolution
trade-offs."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import CodeFile, FileDependency
from app.services.dependency_parser import parse_imports, resolve_import


def build_dependency_graph(db: Session, repository_id: str) -> int:
    """Rebuilds all dependency edges for a repository from scratch. Returns
    the number of edges created."""
    db.query(FileDependency).filter(FileDependency.repository_id == repository_id).delete()

    files = db.query(CodeFile).filter(CodeFile.repository_id == repository_id).all()
    indexed_paths = {f.path: f for f in files}
    created = 0

    for file in files:
        if not file.content:
            continue
        for raw_import in parse_imports(file.language, file.content):
            resolved_path, resolved = resolve_import(file.path, raw_import, indexed_paths)
            to_file = indexed_paths.get(resolved_path) if resolved_path else None
            db.add(FileDependency(
                repository_id=repository_id,
                from_file_id=file.id,
                to_file_id=to_file.id if to_file else None,
                from_path=file.path,
                to_path=resolved_path or raw_import,
                import_raw=raw_import,
                resolved=resolved,
            ))
            created += 1

    db.flush()
    return created
