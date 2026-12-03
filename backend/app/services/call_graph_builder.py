"""
Best-effort function-to-function call graph. Deliberately conservative: a
call edge is only ever recorded when the callee name matches a symbol we
actually extracted elsewhere in the repository (see symbol_extractor.py).
Calls to stdlib/third-party functions, or anything we didn't index, are
simply not recorded — we never invent a target. Languages with no symbol
patterns in symbol_extractor.py (and therefore no symbols to resolve
against) gracefully produce zero call edges rather than erroring.

This is a lexical approximation, not a real call graph: it doesn't do scope
resolution, so `obj.method()` calls are matched on the bare method name only,
and a call inside a string/comment can false-positive if it looks like
`name(`. Documented limitation, consistent with the rest of Phase 2's
"pragmatic, disclosed, not a full language server" approach.
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.models import CallEdge, CodeFile, Symbol

_CALL_RE = re.compile(r"\b([A-Za-z_]\w*)\s*\(")

# Only languages with symbol extraction support can meaningfully produce a
# call graph — this mirrors symbol_extractor._PATTERNS' language set.
_SUPPORTED_LANGUAGES = {"Python", "JavaScript", "TypeScript", "Java", "Go", "Rust", "Ruby"}

_KEYWORDS: dict[str, set[str]] = {
    "Python": {"if", "for", "while", "with", "except", "elif", "return", "print", "super",
               "lambda", "assert", "yield", "raise", "def", "class"},
    "JavaScript": {"if", "for", "while", "switch", "catch", "return", "function", "typeof",
                   "new", "super", "constructor"},
    "TypeScript": {"if", "for", "while", "switch", "catch", "return", "function", "typeof",
                   "new", "super", "constructor", "interface"},
    "Java": {"if", "for", "while", "switch", "catch", "return", "new", "super", "this"},
    "Go": {"if", "for", "switch", "return", "func", "range", "select"},
    "Rust": {"if", "for", "while", "match", "return", "fn", "loop"},
    "Ruby": {"if", "for", "while", "unless", "case", "return", "def", "super", "new"},
}


def build_call_graph(db: Session, repository_id: str) -> int:
    """Rebuilds all call edges for a repository from scratch. Returns the
    number of edges created."""
    db.query(CallEdge).filter(CallEdge.repository_id == repository_id).delete()

    files = db.query(CodeFile).filter(CodeFile.repository_id == repository_id).all()
    symbols = db.query(Symbol).filter(Symbol.repository_id == repository_id).all()

    by_name: dict[str, list[Symbol]] = {}
    by_file: dict[str, list[Symbol]] = {}
    for sym in symbols:
        by_name.setdefault(sym.name, []).append(sym)
        by_file.setdefault(sym.file_id, []).append(sym)

    files_by_id = {f.id: f for f in files}
    created = 0

    for file in files:
        if file.language not in _SUPPORTED_LANGUAGES or not file.content:
            continue
        file_symbols = sorted(by_file.get(file.id, []), key=lambda s: s.line_number)
        if not file_symbols:
            continue

        lines = file.content.splitlines()
        keywords = _KEYWORDS.get(file.language, set())

        for idx, sym in enumerate(file_symbols):
            body_start = sym.line_number  # 0-indexed: the line *after* the declaration
            body_end = file_symbols[idx + 1].line_number - 1 if idx + 1 < len(file_symbols) else len(lines)
            body_end = max(body_start, body_end)
            seen_callees: set[str] = set()

            for offset, line in enumerate(lines[body_start:body_end]):
                for match in _CALL_RE.finditer(line):
                    name = match.group(1)
                    if name in keywords or name in seen_callees:
                        continue
                    candidates = by_name.get(name, [])
                    if not candidates:
                        continue  # not a known symbol — do not fabricate an edge
                    same_file = [s for s in candidates if s.file_id == file.id]
                    target = same_file[0] if same_file else candidates[0]
                    seen_callees.add(name)
                    db.add(CallEdge(
                        repository_id=repository_id,
                        caller_symbol_id=sym.id,
                        caller_name=sym.name,
                        callee_name=name,
                        callee_symbol_id=target.id,
                        file_id=file.id,
                        line_number=body_start + offset + 1,
                    ))
                    created += 1

    db.flush()
    return created
