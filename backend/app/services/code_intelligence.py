"""
AI Code Understanding (Phase 2 cont.). Implemented as deterministic, static-
analysis-driven heuristics — reading symbols, imports, docstrings/leading
comments, and the dependency/call graphs already built — rather than calling
an external LLM. This keeps the feature fully functional with zero AI
provider keys configured (same guarantee the rest of the platform makes,
see app/ai/providers/heuristic_provider.py) and avoids presenting
low-confidence LLM guesses about code as authoritative. It is honestly a
summarizer, not a general-purpose reasoning engine: it describes what the
static analysis found, not free-form generated prose.
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.models import CallEdge, CodeFile, FileDependency, Repository, Symbol
from app.services.dependency_parser import parse_imports

_DOCSTRING_RE = {
    "Python": re.compile(r'^\s*(?:"""|\'\'\')(.*?)(?:"""|\'\'\')', re.DOTALL),
}
_LINE_COMMENT_PREFIXES = {
    "Python": "#", "Ruby": "#", "Shell": "#", "YAML": "#",
    "JavaScript": "//", "TypeScript": "//", "Java": "//", "Go": "//",
    "Rust": "//", "C": "//", "C++": "//", "C#": "//",
}


def _leading_comment_block(lines: list[str], start_idx: int, language: str) -> str:
    """Collects a contiguous block of line-comments immediately above
    `start_idx` (0-indexed), most-recent-first order reversed to reading order."""
    prefix = _LINE_COMMENT_PREFIXES.get(language)
    if not prefix:
        return ""
    collected = []
    i = start_idx - 1
    while i >= 0:
        stripped = lines[i].strip()
        if stripped.startswith(prefix):
            collected.append(stripped.lstrip(prefix).strip())
            i -= 1
        elif stripped == "":
            break
        else:
            break
    collected.reverse()
    return " ".join(collected)[:400]


def _docstring_for_symbol(content: str, symbol: Symbol, language: str) -> str:
    lines = content.splitlines()
    idx = symbol.line_number - 1
    if language == "Python" and idx + 1 < len(lines):
        rest = "\n".join(lines[idx + 1: idx + 15])
        m = _DOCSTRING_RE["Python"].match(rest.lstrip())
        if m:
            return " ".join(m.group(1).split())[:400]
    return _leading_comment_block(lines, idx, language)


def search_code(db: Session, repository_ids: list[str], q: str, limit: int = 50) -> list[dict]:
    """Case-insensitive substring search across indexed file content. Pulled
    out of app/routers/repositories.py's `search_code` endpoint so the
    Workflow Automation Engine's `source_search` step can call the exact
    same logic instead of duplicating it (see app/services/workflow_engine.py)."""
    if not repository_ids:
        return []
    query = db.query(CodeFile).filter(
        CodeFile.repository_id.in_(repository_ids),
        CodeFile.content.isnot(None),
        CodeFile.content.ilike(f"%{q}%"),
    ).limit(limit * 3)  # over-fetch files; we return one match per matching line, capped below

    results: list[dict] = []
    q_lower = q.lower()
    for file in query.all():
        lines = file.content.splitlines()
        for i, line in enumerate(lines):
            if q_lower in line.lower():
                context_start = max(0, i - 1)
                context_end = min(len(lines), i + 2)
                results.append({
                    "file_id": file.id, "repository_id": file.repository_id, "path": file.path,
                    "language": file.language, "line_number": i + 1, "line_text": line.strip()[:300],
                    "match_context": [l.strip()[:300] for l in lines[context_start:context_end]],
                })
                if len(results) >= limit:
                    return results
    return results


def search_symbols(db: Session, repository_ids: list[str], q: str, kind: str | None = None, limit: int = 50) -> list[dict]:
    """Cross-file symbol search by name. Pulled out of
    app/routers/repositories.py's `search_symbols` endpoint for the same
    reason as `search_code` above."""
    if not repository_ids:
        return []
    query = db.query(Symbol, CodeFile.path).join(CodeFile, Symbol.file_id == CodeFile.id).filter(
        Symbol.repository_id.in_(repository_ids),
        Symbol.name.ilike(f"%{q}%"),
    )
    if kind:
        query = query.filter(Symbol.kind == kind)

    out = []
    for symbol, path in query.order_by(Symbol.name).limit(limit).all():
        out.append({
            "id": symbol.id, "file_id": symbol.file_id, "repository_id": symbol.repository_id,
            "name": symbol.name, "kind": symbol.kind, "line_number": symbol.line_number,
            "signature": symbol.signature, "file_path": path,
        })
    return out


def summarize_symbol(db: Session, symbol: Symbol) -> dict:
    file = db.query(CodeFile).filter(CodeFile.id == symbol.file_id).first()
    doc = _docstring_for_symbol(file.content, symbol, file.language) if file and file.content else ""

    callers = db.query(CallEdge).filter(CallEdge.callee_symbol_id == symbol.id).count()
    callees = db.query(CallEdge).filter(CallEdge.caller_symbol_id == symbol.id).count()

    kind_label = {"function": "Function", "method": "Method", "class": "Class", "interface": "Interface"}
    parts = [f"{kind_label.get(symbol.kind, symbol.kind.title())} `{symbol.name}`"]
    if file:
        parts.append(f"defined in {file.path} at line {symbol.line_number}.")
    if doc:
        parts.append(f"Documented as: \"{doc}\"")
    if callers or callees:
        bits = []
        if callers:
            bits.append(f"called from {callers} known location{'s' if callers != 1 else ''}")
        if callees:
            bits.append(f"calls {callees} other known symbol{'s' if callees != 1 else ''}")
        parts.append("It is " + " and ".join(bits) + ".")
    elif symbol.kind in ("function", "method"):
        parts.append("No calls to or from other indexed symbols were detected.")

    return {
        "symbol_id": symbol.id, "name": symbol.name, "kind": symbol.kind,
        "signature": symbol.signature, "file_path": file.path if file else "",
        "line_number": symbol.line_number, "documentation": doc,
        "summary": " ".join(parts), "caller_count": callers, "callee_count": callees,
    }


def summarize_file(db: Session, file: CodeFile) -> dict:
    symbols = db.query(Symbol).filter(Symbol.file_id == file.id).order_by(Symbol.line_number).all()
    imports = parse_imports(file.language, file.content or "")

    kind_counts: dict[str, int] = {}
    for s in symbols:
        kind_counts[s.kind] = kind_counts.get(s.kind, 0) + 1

    incoming = db.query(FileDependency).filter(FileDependency.to_file_id == file.id).count()
    outgoing = db.query(FileDependency).filter(FileDependency.from_file_id == file.id).count()

    lines = (file.content or "").splitlines()
    file_doc = ""
    if file.language == "Python" and lines:
        m = _DOCSTRING_RE["Python"].match("\n".join(lines[:15]).lstrip())
        if m:
            file_doc = " ".join(m.group(1).split())[:400]
    if not file_doc:
        file_doc = _leading_comment_block(lines, min(3, len(lines)), file.language)

    parts = [f"{file.path} ({file.language or 'unknown language'}, {file.lines_of_code} lines)."]
    if file_doc:
        parts.append(f"Header comment: \"{file_doc}\"")
    if kind_counts:
        breakdown = ", ".join(f"{count} {kind}{'s' if count != 1 else ''}" for kind, count in kind_counts.items())
        parts.append(f"Declares {breakdown}.")
    else:
        parts.append("No function/class declarations were detected (may be config, markup, or an unsupported language for symbol extraction).")
    if imports:
        parts.append(f"Imports {len(imports)} module{'s' if len(imports) != 1 else ''} "
                      f"(e.g. {', '.join(imports[:3])}{'...' if len(imports) > 3 else ''}).")
    if incoming or outgoing:
        parts.append(f"Referenced by {incoming} other indexed file{'s' if incoming != 1 else ''}; "
                      f"depends on {outgoing} other indexed file{'s' if outgoing != 1 else ''}.")

    return {
        "file_id": file.id, "path": file.path, "language": file.language,
        "lines_of_code": file.lines_of_code, "symbol_count": len(symbols),
        "symbol_breakdown": kind_counts, "import_count": len(imports),
        "incoming_dependents": incoming, "outgoing_dependencies": outgoing,
        "documentation": file_doc, "summary": " ".join(parts),
    }


_CONSTRUCT_PATTERNS = [
    ("loop", re.compile(r"\b(for|while)\b")),
    ("conditional", re.compile(r"\b(if|elif|else|switch|case)\b")),
    ("error handling", re.compile(r"\b(try|except|catch|rescue|finally|raise|throw)\b")),
    ("function/method definition", re.compile(r"\b(def|function|fn|func)\b")),
    ("class definition", re.compile(r"\bclass\b")),
    ("async/concurrency", re.compile(r"\b(async|await|goroutine|Thread|Promise)\b")),
    ("I/O or network call", re.compile(r"\b(open|read|write|fetch|request|http|socket|query)\b", re.IGNORECASE)),
]


def explain_code(snippet: str, language: str = "") -> dict:
    """Heuristic plain-English breakdown of a code snippet: detects common
    constructs by keyword pattern and reports line count / structure, rather
    than attempting a full semantic explanation."""
    lines = [l for l in snippet.splitlines() if l.strip()]
    found = []
    for label, pattern in _CONSTRUCT_PATTERNS:
        matches = pattern.findall(snippet)
        if matches:
            found.append({"construct": label, "occurrences": len(matches)})

    summary_bits = [f"{len(lines)} non-blank line{'s' if len(lines) != 1 else ''}"]
    if language:
        summary_bits.append(f"in {language}")
    if found:
        summary_bits.append("containing " + ", ".join(f"{f['construct']}" for f in found))
    else:
        summary_bits.append("with no recognizable control-flow constructs (likely straight-line/declarative code)")

    return {
        "line_count": len(lines),
        "constructs_detected": found,
        "explanation": " ".join(summary_bits).capitalize() + ".",
    }


def related_files(db: Session, repository_id: str, file: CodeFile, limit: int = 10) -> list[dict]:
    """Files connected via the dependency graph (either direction) — the
    most direct, non-speculative notion of "related" this codebase has."""
    outgoing = (
        db.query(FileDependency, CodeFile)
        .join(CodeFile, FileDependency.to_file_id == CodeFile.id)
        .filter(FileDependency.from_file_id == file.id, FileDependency.resolved.is_(True))
        .all()
    )
    incoming = (
        db.query(FileDependency, CodeFile)
        .join(CodeFile, FileDependency.from_file_id == CodeFile.id)
        .filter(FileDependency.to_file_id == file.id)
        .all()
    )

    seen: dict[str, dict] = {}
    for dep, related in outgoing:
        seen[related.id] = {"file_id": related.id, "path": related.path, "language": related.language,
                             "relationship": "imports"}
    for dep, related in incoming:
        if related.id in seen:
            seen[related.id]["relationship"] = "mutual"
        else:
            seen[related.id] = {"file_id": related.id, "path": related.path, "language": related.language,
                                 "relationship": "imported_by"}
    return list(seen.values())[:limit]


def impacted_files(db: Session, repository_id: str, file: CodeFile, max_depth: int = 2, limit: int = 25) -> list[dict]:
    """Reverse-dependency BFS: files that (transitively, up to max_depth
    hops) depend on `file`, i.e. what might break if it changes."""
    visited: dict[str, int] = {}
    frontier = [file.id]
    depth = 0
    while frontier and depth < max_depth:
        depth += 1
        edges = db.query(FileDependency, CodeFile).join(
            CodeFile, FileDependency.from_file_id == CodeFile.id
        ).filter(FileDependency.to_file_id.in_(frontier)).all()
        next_frontier = []
        for dep, dependent in edges:
            if dependent.id == file.id or dependent.id in visited:
                continue
            visited[dependent.id] = depth
            next_frontier.append(dependent.id)
        frontier = next_frontier

    if not visited:
        return []
    files = db.query(CodeFile).filter(CodeFile.id.in_(visited.keys())).all()
    out = [{"file_id": f.id, "path": f.path, "language": f.language, "hops": visited[f.id]} for f in files]
    out.sort(key=lambda r: r["hops"])
    return out[:limit]


def navigate(db: Session, repository_id: str, query: str) -> dict:
    """
    Lightweight code-navigation assistant: pattern-matches a handful of
    common navigation intents against indexed metadata (symbols, files,
    calls) and returns structured results plus which intent it matched.
    This intentionally stays a keyword router over real indexed data rather
    than a free-form LLM chat, so it works with zero AI provider keys
    configured and never invents a location that doesn't exist in the index.
    """
    q = query.strip()
    q_lower = q.lower()

    m = re.search(r"(?:what|who)\s+calls\s+(\w+)", q_lower) or re.search(r"callers of (\w+)", q_lower)
    if m:
        name = m.group(1)
        sym = db.query(Symbol).filter(Symbol.repository_id == repository_id, Symbol.name.ilike(name)).first()
        if not sym:
            return {"intent": "find_callers", "target": name, "results": [],
                     "note": f"No indexed symbol named '{name}' was found."}
        rows = (
            db.query(CallEdge, Symbol, CodeFile)
            .join(Symbol, CallEdge.caller_symbol_id == Symbol.id)
            .join(CodeFile, CallEdge.file_id == CodeFile.id)
            .filter(CallEdge.callee_symbol_id == sym.id)
            .all()
        )
        return {"intent": "find_callers", "target": sym.name, "results": [
            {"caller": s.name, "file_path": f.path, "line_number": e.line_number} for e, s, f in rows
        ]}

    m = re.search(r"where\s+is\s+(\w+)\s+defined", q_lower) or re.search(r"(?:find|locate|show)\s+(?:function|class|method)?\s*(\w+)", q_lower)
    if m:
        name = m.group(1)
        syms = db.query(Symbol).filter(Symbol.repository_id == repository_id, Symbol.name.ilike(name)).all()
        if not syms:
            return {"intent": "find_definition", "target": name, "results": [],
                     "note": f"No indexed symbol named '{name}' was found."}
        results = []
        for s in syms:
            f = db.query(CodeFile).filter(CodeFile.id == s.file_id).first()
            results.append({"name": s.name, "kind": s.kind, "file_path": f.path if f else "",
                             "line_number": s.line_number, "signature": s.signature})
        return {"intent": "find_definition", "target": name, "results": results}

    m = re.search(r"(?:show|open|find)\s+file\s+(\S+)", q_lower)
    if m:
        path_fragment = m.group(1)
        files = db.query(CodeFile).filter(
            CodeFile.repository_id == repository_id, CodeFile.path.ilike(f"%{path_fragment}%")
        ).limit(10).all()
        return {"intent": "find_file", "target": path_fragment,
                "results": [{"file_id": f.id, "path": f.path, "language": f.language} for f in files]}

    # Fallback: treat the whole query as a symbol/file search term.
    syms = db.query(Symbol).filter(
        Symbol.repository_id == repository_id, Symbol.name.ilike(f"%{q}%")
    ).limit(10).all()
    results = []
    for s in syms:
        f = db.query(CodeFile).filter(CodeFile.id == s.file_id).first()
        results.append({"name": s.name, "kind": s.kind, "file_path": f.path if f else "",
                         "line_number": s.line_number})
    return {"intent": "general_search", "target": q, "results": results,
            "note": "No specific navigation intent matched — showing symbol name matches." if results else
                    "No matches found for this query."}
