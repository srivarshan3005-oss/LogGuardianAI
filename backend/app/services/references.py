"""
Cross-reference search: given a symbol name, find every line across indexed
files that references it — not just the declaration site(s) already covered
by symbol search. This is intentionally a whole-word, case-sensitive literal
match (not a substring match like the general code search) to keep results
precise for identifiers, and it's still a lexical match rather than a
resolved reference (no scope/type analysis) — consistent with the rest of
Phase 2's disclosed "pragmatic, not a language server" scope.
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.models import CodeFile, Symbol


def find_references(db: Session, repository_ids: list[str], symbol_name: str, limit: int = 200) -> list[dict]:
    if not repository_ids or not symbol_name.strip():
        return []

    pattern = re.compile(r"\b" + re.escape(symbol_name) + r"\b")
    declaration_lines: set[tuple[str, int]] = {
        (sym_file_id, line_number)
        for sym_file_id, line_number in db.query(Symbol.file_id, Symbol.line_number)
        .filter(Symbol.repository_id.in_(repository_ids), Symbol.name == symbol_name)
        .all()
    }

    files = db.query(CodeFile).filter(
        CodeFile.repository_id.in_(repository_ids),
        CodeFile.content.isnot(None),
        CodeFile.content.ilike(f"%{symbol_name}%"),
    ).all()

    results: list[dict] = []
    for file in files:
        for i, line in enumerate(file.content.splitlines(), start=1):
            if not pattern.search(line):
                continue
            results.append({
                "file_id": file.id, "repository_id": file.repository_id, "path": file.path,
                "language": file.language, "line_number": i, "line_text": line.strip()[:300],
                "is_declaration": (file.id, i) in declaration_lines,
            })
            if len(results) >= limit:
                return results
    return results
