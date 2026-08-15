"""
AI Repository Assistant (Phase 2 cont.). This is the feature that ties every
other Repository Intelligence capability together: it builds a bounded
"context bundle" from the context graph, dependency graph, call graph,
semantic search, repository health, and (when a base/head pair is given)
the diff engine, then either

  1. hands that bundle to a real LLM provider (Claude/OpenAI/Gemini) as
     structured prompt context and asks it to answer in JSON, citing real
     file/symbol ids from the bundle — never inventing a path that isn't in
     the index; or
  2. composes a deterministic, heuristic answer directly from the same
     bundle when no external provider is configured/allowed, so the
     assistant is never a "requires an API key" feature (same guarantee
     every other AI-touching feature in this codebase makes — see
     app/ai/providers/heuristic_provider.py).

Nothing here re-implements graph traversal, symbol summarization, or
semantic ranking — it only calls the existing services and reshapes their
output into prompt text / a citation list. This module has no direct SQL of
its own beyond simple lookups needed to build citations.
"""
from __future__ import annotations

import re
from collections import defaultdict

from sqlalchemy.orm import Session

from app.models import CodeFile, FileDependency, Repository, Symbol
from app.services import code_intelligence, context_graph, repository_health, semantic_search

MAX_HISTORY_TURNS = 8          # bounds how much prior conversation is replayed into the prompt
MAX_SEMANTIC_HITS = 6
MAX_CITED_FILES = 5
MAX_CITED_SYMBOLS = 8
MAX_CONTENT_PREVIEW = 1200     # chars of file content shown per cited file in the prompt

_TEST_PATH_HINTS = re.compile(r"(^|/)(tests?|__tests__|spec)(/|$)|(_test\.|\.test\.|_spec\.|\.spec\.|test_)", re.IGNORECASE)
_SECRET_LITERAL_RE = re.compile(
    r"""(?:api[_-]?key|secret|password|token|access[_-]?key)\s*[:=]\s*["'][^"'\s]{6,}["']""",
    re.IGNORECASE,
)
_DANGEROUS_CALL_RE = re.compile(
    r"\b(eval|exec|os\.system|subprocess\.Popen|subprocess\.call|pickle\.loads|yaml\.load|md5|marshal\.loads)\s*\(",
)
_SQL_STRING_CONCAT_RE = re.compile(
    r"""(?:SELECT|INSERT|UPDATE|DELETE)\b.{0,80}["']\s*\+|f["'].{0,120}(?:SELECT|INSERT|UPDATE|DELETE)\b""",
    re.IGNORECASE,
)
_NESTED_LOOP_RE = re.compile(r"\b(for|while)\b")
_IO_IN_LOOP_HINTS = re.compile(r"\b(query|fetch|request|http|execute|save|commit)\b", re.IGNORECASE)

_ENTRYPOINT_STEMS = {
    "main", "app", "index", "server", "cli", "__main__", "manage", "run", "wsgi", "asgi",
}


# ---------------------------------------------------------------------------
# AI Context Builder — combines every other Repository Intelligence service
# into one bounded bundle. Reused by both Q&A and (indirectly, since Q&A is
# the primary consumer) the conversation API. Exposed directly too (see
# app/routers/repository_assistant.py's /assistant/context) so the frontend
# can render "what the assistant is looking at" independent of asking a
# question.
# ---------------------------------------------------------------------------

def build_context(db: Session, repository_id: str, *, question: str = "", path: str | None = None,
                   max_semantic: int = MAX_SEMANTIC_HITS) -> dict:
    """Combines context graph, dependency graph, call graph, semantic
    search, and repository health signals into one bounded bundle. Every
    sub-signal is capped so this stays cheap even on a large repository —
    consistent with the bounded-cost philosophy the rest of Phase 2 uses
    (see repository_diff.py's deep_limit, context_graph.py's max_nodes)."""
    semantic_hits: list[dict] = []
    if question.strip():
        semantic_hits = semantic_search.semantic_search(db, [repository_id], question, limit=max_semantic)

    focused_file: dict | None = None
    related_files: list[dict] = []
    impacted_files: list[dict] = []
    focused_symbols: list[dict] = []
    if path:
        file = db.query(CodeFile).filter(CodeFile.repository_id == repository_id, CodeFile.path == path).first()
        if file:
            focused_file = code_intelligence.summarize_file(db, file)
            related_files = code_intelligence.related_files(db, repository_id, file, limit=8)
            impacted_files = code_intelligence.impacted_files(db, repository_id, file, limit=8)
            focused_symbols = [
                {"symbol_id": s.id, "name": s.name, "kind": s.kind, "line_number": s.line_number}
                for s in db.query(Symbol).filter(Symbol.file_id == file.id).order_by(Symbol.line_number).limit(30).all()
            ]

    metrics = repository_health.code_metrics(db, repository_id)
    hotspots = repository_health.risk_hotspots(db, repository_id, limit=5)

    return {
        "repository_id": repository_id,
        "question": question,
        "path": path,
        "semantic_hits": semantic_hits,
        "focused_file": focused_file,
        "focused_symbols": focused_symbols,
        "related_files": related_files,
        "impacted_files": impacted_files,
        "metrics": metrics,
        "hotspots": hotspots.get("hotspots", []),
    }


def _candidate_files_for_answer(db: Session, context: dict) -> list[CodeFile]:
    """The files the answer/citations should be drawn from: the focused
    file (if any) first, then the top semantic-search hits, deduplicated
    and bounded to MAX_CITED_FILES."""
    ids: list[str] = []
    if context.get("focused_file"):
        ids.append(context["focused_file"]["file_id"])
    for hit in context.get("semantic_hits", []):
        if hit["file_id"] not in ids:
            ids.append(hit["file_id"])
    ids = ids[:MAX_CITED_FILES]
    if not ids:
        return []
    files = db.query(CodeFile).filter(CodeFile.id.in_(ids)).all()
    by_id = {f.id: f for f in files}
    return [by_id[i] for i in ids if i in by_id]


# ---------------------------------------------------------------------------
# Repository Q&A (heuristic path) — deterministic answer composed directly
# from the context bundle, with citations to real indexed files/symbols.
# This is what the assistant falls back to (and, with zero AI provider keys
# configured, always uses) — never a "the AI is unavailable" dead end.
# ---------------------------------------------------------------------------

def heuristic_answer(db: Session, repository_id: str, question: str, context: dict) -> dict:
    files = _candidate_files_for_answer(db, context)
    cited_files = [{"file_id": f.id, "path": f.path, "language": f.language} for f in files]

    cited_symbols: list[dict] = []
    q_terms = [t for t in semantic_search.tokenize(question) if len(t) > 2]
    if files:
        symbol_rows = db.query(Symbol).filter(Symbol.file_id.in_([f.id for f in files])).all()
        # Prefer symbols whose name overlaps a term in the question, then fill
        # with the first few declared symbols per file, so the citation list
        # is never empty just because the question used different wording.
        scored = []
        for s in symbol_rows:
            name_terms = set(semantic_search.tokenize(s.name))
            overlap = len(name_terms & set(q_terms))
            scored.append((overlap, s))
        scored.sort(key=lambda t: (-t[0], t[1].line_number))
        by_id = {f.id: f for f in files}
        for _, s in scored[:MAX_CITED_SYMBOLS]:
            cited_symbols.append({
                "symbol_id": s.id, "name": s.name, "kind": s.kind,
                "file_path": by_id[s.file_id].path if s.file_id in by_id else "",
                "line_number": s.line_number,
            })

    parts: list[str] = []
    if not question.strip():
        parts.append("Ask a question about this repository — e.g. \"where is authentication handled\" "
                      "or \"what does the sync service do\" — and I'll answer using the indexed code.")
    elif not files:
        metrics = context.get("metrics", {})
        parts.append(
            f"I couldn't find any indexed file whose content or path closely matches that question. "
            f"This repository has {metrics.get('file_count', 0)} indexed file(s) across "
            f"{len(metrics.get('language_breakdown', {}))} language(s) — try mentioning a file name, "
            f"function name, or a more specific term from the code."
        )
    else:
        top = files[0]
        summary = code_intelligence.summarize_file(db, top)
        parts.append(f"Based on the indexed code, the most relevant file is `{top.path}`. {summary['summary']}")
        if len(files) > 1:
            others = ", ".join(f"`{f.path}`" for f in files[1:])
            parts.append(f"Also relevant: {others}.")
        if cited_symbols:
            names = ", ".join(f"`{s['name']}`" for s in cited_symbols[:5])
            parts.append(f"Notable symbols there: {names}.")
        impacted = context.get("impacted_files") or []
        if context.get("path") and impacted:
            parts.append(
                f"Changing `{context['path']}` could affect {len(impacted)} other indexed file(s), "
                f"including `{impacted[0]['path']}`."
            )

    confidence = 30 if not question.strip() else (65 if files else 20)
    return {
        "answer": " ".join(parts),
        "cited_files": cited_files,
        "cited_symbols": cited_symbols,
        "confidence": confidence,
    }


def build_prompt(repo: Repository, question: str, context: dict, history: list[dict] | None = None) -> tuple[str, str]:
    """Builds the (system, prompt) pair for the LLM-backed path. The prompt
    embeds only real, already-fetched data (file summaries/snippets, related/
    impacted paths, metrics) — the model is explicitly told to cite only
    file paths and symbol names present in this context, not to invent
    others."""
    system = (
        "You are LogGuardian AI's Repository Assistant. You answer questions about ONE connected "
        "source repository using ONLY the indexed context provided below — you never invent file "
        "paths, symbol names, or behavior that isn't shown here. If the context doesn't contain "
        "enough information to answer confidently, say so plainly rather than guessing. "
        'Respond ONLY with raw JSON: {"answer": string, "cited_files": string[] (file paths from '
        'the context, only ones you actually used), "cited_symbols": string[] (symbol names from '
        'the context, only ones you actually used), "confidence": integer 0-100}.'
    )

    lines = [f"Repository: {repo.owner}/{repo.name} (default branch: {repo.default_branch})"]
    metrics = context.get("metrics", {})
    if metrics:
        lines.append(
            f"Repo stats: {metrics.get('file_count', 0)} files, {metrics.get('total_lines', 0)} lines, "
            f"languages: {', '.join(metrics.get('language_breakdown', {}).keys()) or 'unknown'}."
        )

    if context.get("focused_file"):
        f = context["focused_file"]
        lines.append(f"\nFocused file: {f['path']} ({f['language']}, {f['lines_of_code']} lines)")
        lines.append(f"Summary: {f['summary']}")
        if context.get("focused_symbols"):
            syms = ", ".join(f"{s['name']} ({s['kind']}, line {s['line_number']})" for s in context["focused_symbols"][:15])
            lines.append(f"Symbols in this file: {syms}")
        if context.get("related_files"):
            lines.append("Related files: " + ", ".join(r["path"] for r in context["related_files"][:8]))
        if context.get("impacted_files"):
            lines.append("Files impacted if this changes: " + ", ".join(r["path"] for r in context["impacted_files"][:8]))

    if context.get("semantic_hits"):
        lines.append("\nSemantically relevant files for this question (path — snippet):")
        for hit in context["semantic_hits"]:
            lines.append(f"- {hit['path']} — {hit['snippet'][:200]}")

    if context.get("hotspots"):
        lines.append("\nKnown risk hotspots in this repository: " +
                      ", ".join(h["path"] for h in context["hotspots"][:5]))

    if history:
        lines.append("\nConversation so far:")
        for turn in history[-MAX_HISTORY_TURNS:]:
            lines.append(f"{turn['role']}: {turn['content'][:400]}")

    lines.append(f"\nQuestion: {question}")
    return system, "\n".join(lines)


# ---------------------------------------------------------------------------
# Architecture Understanding — module relationships, service dependencies,
# and application flow, derived from the same dependency graph Phase 2
# already builds (grouped by top-level path segment as a pragmatic proxy
# for "module"/"service" boundary — a documented heuristic, not a build-
# system-aware module resolver).
# ---------------------------------------------------------------------------

def _module_of(path: str) -> str:
    parts = path.split("/")
    if len(parts) == 1:
        return "(root)"
    return parts[0]


def explain_architecture(db: Session, repository_id: str) -> dict:
    files = db.query(CodeFile).filter(CodeFile.repository_id == repository_id).all()
    if not files:
        return {"repository_id": repository_id, "modules": [], "entrypoints": [], "flow": [],
                "summary": "No indexed files yet — sync this repository first."}

    file_module = {f.id: _module_of(f.path) for f in files}
    module_files: dict[str, list[CodeFile]] = defaultdict(list)
    for f in files:
        module_files[file_module[f.id]].append(f)

    edges = db.query(FileDependency).filter(
        FileDependency.repository_id == repository_id, FileDependency.resolved.is_(True),
        FileDependency.to_file_id.isnot(None),
    ).all()

    depends_on: dict[str, set[str]] = defaultdict(set)
    depended_on_by: dict[str, set[str]] = defaultdict(set)
    for e in edges:
        from_mod = file_module.get(e.from_file_id)
        to_mod = file_module.get(e.to_file_id)
        if not from_mod or not to_mod or from_mod == to_mod:
            continue
        depends_on[from_mod].add(to_mod)
        depended_on_by[to_mod].add(from_mod)

    entrypoint_files = [
        f for f in files
        if f.path.rsplit("/", 1)[-1].split(".")[0].lower() in _ENTRYPOINT_STEMS
    ]

    modules = []
    for name, mfiles in sorted(module_files.items(), key=lambda kv: -len(kv[1])):
        languages: dict[str, int] = defaultdict(int)
        for f in mfiles:
            languages[f.language or "Other"] += 1
        modules.append({
            "name": name,
            "file_count": len(mfiles),
            "total_lines": sum(f.lines_of_code for f in mfiles),
            "languages": dict(languages),
            "depends_on": sorted(depends_on.get(name, set())),
            "depended_on_by": sorted(depended_on_by.get(name, set())),
            "entrypoint": any(f in entrypoint_files for f in mfiles),
        })

    flow: list[dict] = []
    for ep in entrypoint_files[:5]:
        chain = context_graph.dependency_chain(db, repository_id, ep.id, max_depth=5)
        ordered = sorted(chain["chain"], key=lambda c: c["depth"])
        flow.append({
            "entrypoint": ep.path,
            "sequence": [c["path"] for c in ordered],
        })

    top_modules = sorted(modules, key=lambda m: len(m["depended_on_by"]), reverse=True)[:3]
    summary_bits = [
        f"{len(modules)} top-level module(s) detected across {len(files)} indexed file(s)."
    ]
    if entrypoint_files:
        summary_bits.append(
            f"Likely entrypoint(s): {', '.join(f.path for f in entrypoint_files[:5])}."
        )
    if top_modules and any(m["depended_on_by"] for m in top_modules):
        summary_bits.append(
            "Most depended-on module(s): " +
            ", ".join(f"{m['name']} ({len(m['depended_on_by'])} dependent module(s))"
                      for m in top_modules if m["depended_on_by"])
            + "."
        )

    return {
        "repository_id": repository_id,
        "modules": modules,
        "entrypoints": [{"path": f.path, "language": f.language} for f in entrypoint_files],
        "flow": flow,
        "summary": " ".join(summary_bits),
    }


# ---------------------------------------------------------------------------
# Intelligent Suggestions — related/impacted files (reused as-is from
# code_intelligence), plus four new heuristic scans: missing tests,
# performance, security, and documentation. Every suggestion traces back to
# a concrete file/pattern, same discipline as repository_health's
# recommendations() (which this function also folds in for refactoring).
# ---------------------------------------------------------------------------

def _has_matching_test_file(stem: str, all_paths: set[str]) -> bool:
    stem_lower = stem.lower()
    for p in all_paths:
        pl = p.lower()
        if _TEST_PATH_HINTS.search(pl) and stem_lower in pl:
            return True
    return False


def _missing_tests(files: list[CodeFile]) -> list[dict]:
    all_paths = {f.path for f in files}
    test_files = [f for f in files if _TEST_PATH_HINTS.search(f.path)]
    source_files = [
        f for f in files
        if f not in test_files and f.content and f.language
        and not f.path.endswith((".md", ".json", ".yml", ".yaml", ".txt"))
    ]
    if not test_files:
        return [{
            "file_id": None, "path": None,
            "detail": "No test files were detected anywhere in this repository "
                      "(no path matching tests/, __tests__/, *_test.*, *.spec.*, etc.).",
        }] if source_files else []

    missing = []
    for f in source_files:
        stem = f.path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if not _has_matching_test_file(stem, all_paths):
            missing.append({"file_id": f.id, "path": f.path, "detail": f"No test file found matching `{stem}`."})
    return missing[:25]


def _security_findings(files: list[CodeFile]) -> list[dict]:
    findings = []
    for f in files:
        if not f.content:
            continue
        hits = []
        if _SECRET_LITERAL_RE.search(f.content):
            hits.append("a hardcoded secret-looking literal (api key/password/token assigned to a string)")
        if _DANGEROUS_CALL_RE.search(f.content):
            match = _DANGEROUS_CALL_RE.search(f.content).group(1)
            hits.append(f"a call to `{match}(...)`, which can execute arbitrary code/data if the input isn't trusted")
        if _SQL_STRING_CONCAT_RE.search(f.content):
            hits.append("a SQL-looking string built via concatenation/f-string rather than a parameterized query")
        for h in hits:
            findings.append({"file_id": f.id, "path": f.path, "detail": h})
    return findings[:30]


def _performance_findings(files: list[CodeFile]) -> list[dict]:
    findings = []
    for f in files:
        if not f.content:
            continue
        lines = f.content.splitlines()
        loop_line_idxs = [i for i, l in enumerate(lines) if _NESTED_LOOP_RE.search(l)]
        # Nested loops: a loop keyword whose line is more indented than, and
        # within 15 lines of, a preceding loop keyword line.
        for i in loop_line_idxs:
            indent_i = len(lines[i]) - len(lines[i].lstrip())
            for j in loop_line_idxs:
                if j >= i or i - j > 15:
                    continue
                indent_j = len(lines[j]) - len(lines[j].lstrip())
                if indent_i > indent_j:
                    findings.append({
                        "file_id": f.id, "path": f.path,
                        "detail": f"Nested loop detected around line {j + 1}-{i + 1} — verify this "
                                  f"doesn't scale quadratically (or worse) with input size.",
                    })
                    break
            else:
                continue
            break  # one nested-loop flag per file is enough signal
        for i in loop_line_idxs:
            window = "\n".join(lines[i:i + 8])
            if _IO_IN_LOOP_HINTS.search(window):
                findings.append({
                    "file_id": f.id, "path": f.path,
                    "detail": f"Possible I/O or database call inside a loop near line {i + 1} "
                              f"(N+1-style pattern) — consider batching.",
                })
                break
    return findings[:30]


def _documentation_findings(db: Session, files: list[CodeFile]) -> list[dict]:
    findings = []
    for f in files:
        symbols = db.query(Symbol).filter(Symbol.file_id == f.id).count()
        if symbols == 0:
            continue
        summary = code_intelligence.summarize_file(db, f)
        if not summary["documentation"]:
            findings.append({
                "file_id": f.id, "path": f.path,
                "detail": f"{symbols} declaration(s) but no header comment/docstring detected.",
            })
    return findings[:25]


def intelligent_suggestions(db: Session, repository_id: str, path: str | None = None) -> list[dict]:
    """Every category from the AI Repository Assistant spec: related files,
    impacted files, refactoring, missing tests, performance, security, and
    documentation. When `path` is given, related/impacted are scoped to
    that file and the four scans run only against it (cheap, focused);
    otherwise the scans run repo-wide but bounded to the same file sets
    repository_health already bounds its own signals to."""
    out: list[dict] = []

    if path:
        file = db.query(CodeFile).filter(CodeFile.repository_id == repository_id, CodeFile.path == path).first()
        if not file:
            return [{"category": "error", "severity": "info", "title": "File not found",
                      "description": f"No indexed file at path '{path}'.", "related_paths": []}]
        scan_files = [file]
        for rel in code_intelligence.related_files(db, repository_id, file, limit=10):
            out.append({"category": "related_files", "severity": "info",
                        "title": f"Related: {rel['path']}", "description": f"Relationship: {rel['relationship']}.",
                        "related_paths": [rel["path"]]})
        for imp in code_intelligence.impacted_files(db, repository_id, file, limit=10):
            out.append({"category": "impacted_files", "severity": "medium" if imp["hops"] == 1 else "low",
                        "title": f"Impacted: {imp['path']}",
                        "description": f"{imp['hops']} hop(s) away in the dependency graph.",
                        "related_paths": [imp["path"]]})
    else:
        scan_files = db.query(CodeFile).filter(
            CodeFile.repository_id == repository_id, CodeFile.content.isnot(None)
        ).limit(500).all()

    health_recs = repository_health.recommendations(db, repository_id)
    for rec in health_recs:
        if rec["title"] in ("No indexed files", "No significant issues detected"):
            continue
        out.append({"category": "refactoring", "severity": rec["severity"],
                    "title": rec["title"], "description": rec["description"],
                    "related_paths": rec["related_paths"]})

    for item in _missing_tests(scan_files):
        out.append({"category": "missing_tests", "severity": "medium",
                    "title": f"Missing tests: {item['path']}" if item["path"] else "No tests detected",
                    "description": item["detail"],
                    "related_paths": [item["path"]] if item["path"] else []})

    for item in _security_findings(scan_files):
        out.append({"category": "security", "severity": "high",
                    "title": f"Security: {item['path']}", "description": item["detail"],
                    "related_paths": [item["path"]]})

    for item in _performance_findings(scan_files):
        out.append({"category": "performance", "severity": "medium",
                    "title": f"Performance: {item['path']}", "description": item["detail"],
                    "related_paths": [item["path"]]})

    for item in _documentation_findings(db, scan_files):
        out.append({"category": "documentation", "severity": "low",
                    "title": f"Documentation: {item['path']}", "description": item["detail"],
                    "related_paths": [item["path"]]})

    return out
