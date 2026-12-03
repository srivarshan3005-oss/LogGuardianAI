"""
Repository Health Dashboard (Phase 2 cont.). Every signal below is derived
at query time from tables Phase 2 already builds during sync (CodeFile,
Symbol, FileDependency, CallEdge, FileCommit) — no new tables, no new
build step, and no external analysis service. Consistent with the rest of
this codebase's approach: heuristic, deterministic, disclosed trade-offs
rather than simulated infrastructure.

- Complexity is approximated as 1 + count of loop/conditional/error-handling
  keyword matches (the same construct patterns code_intelligence.explain_code
  uses) — a cyclomatic-complexity-style proxy, not a real AST-based metric.
- "Unused"/"dead" symbols are detected via a single repo-wide identifier
  scan: if a symbol's name never appears anywhere in the indexed content
  beyond its own declaration line(s), it's flagged. This is a lexical
  heuristic (no scope/type resolution) so it can false-positive on symbols
  used only via reflection/dynamic dispatch/an external caller outside the
  indexed repo — documented, not presented as a guarantee.
- Circular dependencies are detected via standard DFS back-edge detection
  over the resolved file-level dependency graph.
- The quality score is a disclosed weighted-penalty model, not an industry
  benchmark — its `factors` breakdown is returned alongside the score so
  the number is never a black box.
"""
from __future__ import annotations

import re
from collections import defaultdict

from sqlalchemy.orm import Session

from app.models import CallEdge, CodeFile, FileDependency, Symbol
from app.services import commit_history
from app.services.code_intelligence import _CONSTRUCT_PATTERNS

_COMPLEXITY_LABELS = {"loop", "conditional", "error handling"}
_COMPLEXITY_PATTERNS = [pattern for label, pattern in _CONSTRUCT_PATTERNS if label in _COMPLEXITY_LABELS]

_IDENTIFIER_RE = re.compile(r"\b[A-Za-z_]\w*\b")
_DUNDER_RE = re.compile(r"^__.+__$")
# Conventionally invoked externally/by a framework/runtime rather than from
# other indexed code — excluding these keeps "dead symbols" focused on
# genuinely orphaned code rather than known entry points.
_ENTRYPOINT_NAMES = {"main", "init", "setup", "run", "handler", "handle"}

LARGE_FILE_THRESHOLD = 500  # lines of code


def _complexity_score(content: str | None) -> int:
    if not content:
        return 0
    score = 1
    for pattern in _COMPLEXITY_PATTERNS:
        score += len(pattern.findall(content))
    return score


def code_metrics(db: Session, repository_id: str) -> dict:
    """Repository-wide code metrics: totals, averages, language mix, and
    how many files exceed the large-file threshold."""
    files = db.query(CodeFile).filter(CodeFile.repository_id == repository_id).all()
    symbol_count = db.query(Symbol).filter(Symbol.repository_id == repository_id).count()

    file_count = len(files)
    total_lines = sum(f.lines_of_code for f in files)
    total_size = sum(f.size_bytes for f in files)

    language_breakdown: dict[str, int] = defaultdict(int)
    for f in files:
        language_breakdown[f.language or "Other"] += 1

    large_file_count = sum(1 for f in files if f.lines_of_code > LARGE_FILE_THRESHOLD)

    return {
        "file_count": file_count,
        "total_lines": total_lines,
        "total_size_bytes": total_size,
        "symbol_count": symbol_count,
        "language_breakdown": dict(language_breakdown),
        "average_file_size_bytes": round(total_size / file_count, 1) if file_count else 0.0,
        "average_lines_per_file": round(total_lines / file_count, 1) if file_count else 0.0,
        "average_symbols_per_file": round(symbol_count / file_count, 2) if file_count else 0.0,
        "large_file_count": large_file_count,
        "large_file_threshold": LARGE_FILE_THRESHOLD,
    }


def largest_files(db: Session, repository_id: str, limit: int = 10) -> list[dict]:
    files = (
        db.query(CodeFile)
        .filter(CodeFile.repository_id == repository_id)
        .order_by(CodeFile.lines_of_code.desc())
        .limit(limit)
        .all()
    )
    return [
        {"file_id": f.id, "path": f.path, "language": f.language,
         "lines_of_code": f.lines_of_code, "size_bytes": f.size_bytes}
        for f in files
    ]


def most_complex_files(db: Session, repository_id: str, limit: int = 10) -> list[dict]:
    files = db.query(CodeFile).filter(
        CodeFile.repository_id == repository_id, CodeFile.content.isnot(None)
    ).all()
    scored = [
        {"file_id": f.id, "path": f.path, "language": f.language,
         "lines_of_code": f.lines_of_code, "complexity_score": _complexity_score(f.content)}
        for f in files
    ]
    scored.sort(key=lambda d: d["complexity_score"], reverse=True)
    return scored[:limit]


def dependency_density(db: Session, repository_id: str) -> dict:
    """Repo-level dependency connectivity: how many resolved/unresolved
    import edges exist relative to the number of files, plus which files
    are the most connected (highest combined in+out degree)."""
    file_count = db.query(CodeFile).filter(CodeFile.repository_id == repository_id).count()
    resolved_count = db.query(FileDependency).filter(
        FileDependency.repository_id == repository_id, FileDependency.resolved.is_(True)
    ).count()
    unresolved_count = db.query(FileDependency).filter(
        FileDependency.repository_id == repository_id, FileDependency.resolved.is_(False)
    ).count()

    max_possible_edges = file_count * (file_count - 1) if file_count > 1 else 0
    density_ratio = round(resolved_count / max_possible_edges, 4) if max_possible_edges else 0.0
    avg_deps_per_file = round(resolved_count / file_count, 2) if file_count else 0.0

    out_degree: dict[str, int] = defaultdict(int)
    in_degree: dict[str, int] = defaultdict(int)
    for from_id, to_id in db.query(FileDependency.from_file_id, FileDependency.to_file_id).filter(
        FileDependency.repository_id == repository_id, FileDependency.resolved.is_(True)
    ).all():
        out_degree[from_id] += 1
        in_degree[to_id] += 1

    files_by_id = {f.id: f.path for f in db.query(CodeFile).filter(CodeFile.repository_id == repository_id).all()}
    combined = {
        fid: out_degree.get(fid, 0) + in_degree.get(fid, 0)
        for fid in set(out_degree) | set(in_degree)
    }
    most_connected = sorted(combined.items(), key=lambda kv: kv[1], reverse=True)[:10]

    return {
        "file_count": file_count,
        "resolved_edge_count": resolved_count,
        "unresolved_edge_count": unresolved_count,
        "average_dependencies_per_file": avg_deps_per_file,
        "density_ratio": density_ratio,
        "most_connected_files": [
            {"path": files_by_id[fid], "in_degree": in_degree.get(fid, 0),
             "out_degree": out_degree.get(fid, 0), "total_degree": degree}
            for fid, degree in most_connected if fid in files_by_id
        ],
    }


def circular_dependencies(db: Session, repository_id: str, limit: int = 20) -> list[dict]:
    """DFS back-edge detection over the resolved file-level dependency
    graph. Each returned cycle lists the file paths in traversal order,
    starting and ending on the same file. Deduplicated by node set so the
    same cycle isn't reported once per entry point."""
    edges = db.query(FileDependency).filter(
        FileDependency.repository_id == repository_id, FileDependency.resolved.is_(True),
        FileDependency.to_file_id.isnot(None),
    ).all()
    if not edges:
        return []

    adjacency: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        adjacency[e.from_file_id].append(e.to_file_id)

    files_by_id = {f.id: f.path for f in db.query(CodeFile).filter(CodeFile.repository_id == repository_id).all()}

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = defaultdict(int)
    cycles: list[list[str]] = []
    seen_cycle_keys: set[frozenset] = set()

    def dfs(node: str, stack: list[str]) -> None:
        if len(cycles) >= limit:
            return
        color[node] = GRAY
        stack.append(node)
        for neighbor in adjacency.get(node, ()):
            if len(cycles) >= limit:
                break
            if color[neighbor] == GRAY:
                idx = stack.index(neighbor)
                cycle_nodes = stack[idx:]
                key = frozenset(cycle_nodes)
                if key not in seen_cycle_keys:
                    seen_cycle_keys.add(key)
                    cycles.append(cycle_nodes + [neighbor])
            elif color[neighbor] == WHITE:
                dfs(neighbor, stack)
        stack.pop()
        color[node] = BLACK

    for node in list(adjacency.keys()):
        if len(cycles) >= limit:
            break
        if color[node] == WHITE:
            dfs(node, [])

    return [
        {"length": len(cycle) - 1, "files": [files_by_id.get(fid, fid) for fid in cycle]}
        for cycle in cycles
    ]


def duplicate_symbols(db: Session, repository_id: str, limit: int = 30) -> list[dict]:
    """Same (name, kind) declared in more than one place across the
    repository. Dunder methods (`__init__`, `__str__`, ...) are excluded —
    those are expected to repeat in every class and aren't a real
    duplication signal."""
    rows = (
        db.query(Symbol, CodeFile.path)
        .join(CodeFile, Symbol.file_id == CodeFile.id)
        .filter(Symbol.repository_id == repository_id)
        .all()
    )
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for sym, path in rows:
        if _DUNDER_RE.match(sym.name):
            continue
        groups[(sym.name, sym.kind)].append(
            {"symbol_id": sym.id, "file_path": path, "line_number": sym.line_number}
        )

    out = [
        {"name": name, "kind": kind, "occurrence_count": len(locations), "locations": locations}
        for (name, kind), locations in groups.items() if len(locations) > 1
    ]
    out.sort(key=lambda d: d["occurrence_count"], reverse=True)
    return out[:limit]


def _global_identifier_counts(files: list[CodeFile]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for f in files:
        if not f.content:
            continue
        for match in _IDENTIFIER_RE.finditer(f.content):
            counts[match.group(0)] += 1
    return counts


def unused_symbols(db: Session, repository_id: str, limit: int = 50) -> list[dict]:
    """Symbols (any kind — function, method, class, interface) whose name
    never appears anywhere in the indexed repository's content beyond its
    own declaration line(s). A single repo-wide identifier scan, so it's
    O(files) rather than O(symbols x files)."""
    files = db.query(CodeFile).filter(CodeFile.repository_id == repository_id).all()
    rows = (
        db.query(Symbol, CodeFile.path)
        .join(CodeFile, Symbol.file_id == CodeFile.id)
        .filter(Symbol.repository_id == repository_id)
        .all()
    )
    if not rows:
        return []

    counts = _global_identifier_counts(files)
    declared_counts: dict[str, int] = defaultdict(int)
    for sym, _ in rows:
        declared_counts[sym.name] += 1

    out = []
    for sym, path in rows:
        if _DUNDER_RE.match(sym.name):
            continue
        if counts.get(sym.name, 0) <= declared_counts[sym.name]:
            out.append({"symbol_id": sym.id, "name": sym.name, "kind": sym.kind,
                        "file_path": path, "line_number": sym.line_number})
    out.sort(key=lambda d: (d["file_path"], d["line_number"]))
    return out[:limit]


def dead_symbols(db: Session, repository_id: str, limit: int = 50,
                  *, unused: list[dict] | None = None) -> list[dict]:
    """Stricter subset of `unused_symbols`: only function/method kinds,
    excluding common entry-point names conventionally invoked externally
    or by a framework/runtime rather than from other indexed code."""
    candidates = unused if unused is not None else unused_symbols(db, repository_id, limit=10_000)
    out = [
        c for c in candidates
        if c["kind"] in ("function", "method") and c["name"].lower() not in _ENTRYPOINT_NAMES
    ]
    return out[:limit]


def risk_hotspots(db: Session, repository_id: str, limit: int = 15) -> dict:
    """Composite "risk" ranking: files that combine high commit churn,
    high heuristic complexity, and many dependents are the riskiest to
    change. Falls back to complexity+dependents only when no commit
    history has been synced yet for this repository (see
    commit_history.bulk_sync_commit_history)."""
    files = db.query(CodeFile).filter(
        CodeFile.repository_id == repository_id, CodeFile.content.isnot(None)
    ).all()
    if not files:
        return {"hotspots": [], "commit_data_available": False}

    commit_counts = {h["path"]: h["commit_count"] for h in commit_history.commit_hotspots(db, repository_id, limit=10_000)}
    commit_data_available = bool(commit_counts)

    in_degree: dict[str, int] = defaultdict(int)
    for (to_id,) in db.query(FileDependency.to_file_id).filter(
        FileDependency.repository_id == repository_id, FileDependency.resolved.is_(True),
        FileDependency.to_file_id.isnot(None),
    ).all():
        in_degree[to_id] += 1

    raw = [(f, _complexity_score(f.content)) for f in files]
    max_complexity = max((c for _, c in raw), default=0) or 1
    max_dependents = max(in_degree.values(), default=0) or 1
    max_commits = max(commit_counts.values(), default=0) or 1

    scored = []
    for f, complexity in raw:
        dependents = in_degree.get(f.id, 0)
        commits = commit_counts.get(f.path, 0)
        norm_complexity = complexity / max_complexity
        norm_dependents = dependents / max_dependents
        if commit_data_available:
            norm_commits = commits / max_commits
            risk_score = round(100 * (0.4 * norm_commits + 0.35 * norm_complexity + 0.25 * norm_dependents), 1)
        else:
            risk_score = round(100 * (0.6 * norm_complexity + 0.4 * norm_dependents), 1)
        if risk_score <= 0:
            continue
        scored.append({
            "file_id": f.id, "path": f.path, "language": f.language,
            "complexity_score": complexity, "commit_count": commits,
            "dependents": dependents, "risk_score": risk_score,
        })
    scored.sort(key=lambda d: d["risk_score"], reverse=True)
    return {"hotspots": scored[:limit], "commit_data_available": commit_data_available}


def quality_score(db: Session, repository_id: str, *, metrics: dict | None = None,
                   cycles: list[dict] | None = None, dup: list[dict] | None = None,
                   dead: list[dict] | None = None, density: dict | None = None) -> dict:
    """Disclosed weighted-penalty score (0-100). Every point deducted is
    itemized in `factors` so the number is never a black box — this is a
    heuristic scoring model over the signals this dashboard already
    computes, not an industry benchmark or third-party analysis."""
    metrics = metrics if metrics is not None else code_metrics(db, repository_id)
    if metrics["file_count"] == 0:
        return {"score": 0.0, "grade": "N/A", "factors": [],
                "note": "No indexed files yet — sync the repository first."}

    cycles = cycles if cycles is not None else circular_dependencies(db, repository_id, limit=50)
    dup = dup if dup is not None else duplicate_symbols(db, repository_id, limit=1000)
    dead = dead if dead is not None else dead_symbols(db, repository_id, limit=1000)
    density = density if density is not None else dependency_density(db, repository_id)

    file_count = metrics["file_count"]
    symbol_count = max(metrics["symbol_count"], 1)
    total_edges = density["resolved_edge_count"] + density["unresolved_edge_count"]

    large_file_ratio = metrics["large_file_count"] / file_count
    dead_ratio = len(dead) / symbol_count
    dup_ratio = sum(d["occurrence_count"] for d in dup) / symbol_count if dup else 0.0
    unresolved_ratio = density["unresolved_edge_count"] / total_edges if total_edges else 0.0

    factors = [
        {"factor": "circular_dependencies",
         "detail": f"{len(cycles)} circular dependency chain(s) detected",
         "points": round(min(len(cycles) * 4, 25), 1)},
        {"factor": "dead_code",
         "detail": f"{len(dead)} function/method(s) appear unused ({round(dead_ratio * 100, 1)}% of symbols)",
         "points": round(min(dead_ratio * 60, 25), 1)},
        {"factor": "duplicate_symbols",
         "detail": f"{len(dup)} symbol name(s) declared more than once",
         "points": round(min(dup_ratio * 40, 15), 1)},
        {"factor": "large_files",
         "detail": f"{metrics['large_file_count']} file(s) exceed {metrics['large_file_threshold']} lines",
         "points": round(min(large_file_ratio * 50, 20), 1)},
        {"factor": "unresolved_dependencies",
         "detail": f"{round(unresolved_ratio * 100, 1)}% of imports could not be resolved to an indexed file",
         "points": round(min(unresolved_ratio * 30, 15), 1)},
    ]
    total_penalty = sum(f["points"] for f in factors)
    score = max(0.0, round(100 - total_penalty, 1))

    if score >= 90:
        grade = "A"
    elif score >= 80:
        grade = "B"
    elif score >= 70:
        grade = "C"
    elif score >= 60:
        grade = "D"
    else:
        grade = "F"

    return {"score": score, "grade": grade, "factors": factors, "note": None}


def recommendations(db: Session, repository_id: str, *, metrics: dict | None = None,
                     cycles: list[dict] | None = None, dup: list[dict] | None = None,
                     dead: list[dict] | None = None, density: dict | None = None,
                     complex_files: list[dict] | None = None,
                     large: list[dict] | None = None) -> list[dict]:
    """Deterministic recommendations derived from the signals above — no
    free-form generation, every recommendation traces back to a specific
    computed signal and the file paths that triggered it."""
    metrics = metrics if metrics is not None else code_metrics(db, repository_id)
    if metrics["file_count"] == 0:
        return [{"severity": "info", "title": "No indexed files",
                 "description": "Sync this repository to generate health recommendations.",
                 "related_paths": []}]

    cycles = cycles if cycles is not None else circular_dependencies(db, repository_id, limit=10)
    dup = dup if dup is not None else duplicate_symbols(db, repository_id, limit=10)
    dead = dead if dead is not None else dead_symbols(db, repository_id, limit=10)
    density = density if density is not None else dependency_density(db, repository_id)
    complex_files = complex_files if complex_files is not None else most_complex_files(db, repository_id, limit=5)
    large = large if large is not None else [
        f for f in largest_files(db, repository_id, limit=file_count_cap(metrics))
        if f["lines_of_code"] > metrics["large_file_threshold"]
    ]

    out = []
    if cycles:
        out.append({
            "severity": "high",
            "title": f"{len(cycles)} circular dependency chain(s) detected",
            "description": "Circular imports make files harder to reason about independently and can "
                            "cause import-order bugs. Consider extracting the shared logic these files "
                            "depend on into a separate module that both can import from.",
            "related_paths": list(dict.fromkeys(p for c in cycles[:3] for p in c["files"]))[:10],
        })
    if dead:
        out.append({
            "severity": "medium",
            "title": f"{len(dead)} function/method(s) appear unused",
            "description": "These symbols have no detected callers or references anywhere else in the "
                            "indexed repository. Verify they aren't invoked dynamically or from outside "
                            "this repository, then consider removing them.",
            "related_paths": list(dict.fromkeys(d["file_path"] for d in dead[:10])),
        })
    if dup:
        out.append({
            "severity": "low",
            "title": f"{len(dup)} symbol name(s) declared more than once",
            "description": "Repeated function/class names across different files can indicate "
                            "copy-pasted code or naming collisions. Review whether these should be "
                            "consolidated into a shared implementation.",
            "related_paths": list(dict.fromkeys(loc["file_path"] for d in dup[:5] for loc in d["locations"]))[:10],
        })
    if large:
        out.append({
            "severity": "medium",
            "title": f"{len(large)} file(s) exceed {metrics['large_file_threshold']} lines",
            "description": "Large files tend to accumulate multiple responsibilities over time. "
                            "Consider splitting them into smaller, more focused modules.",
            "related_paths": [f["path"] for f in large[:10]],
        })
    if complex_files and complex_files[0]["complexity_score"] > 30:
        out.append({
            "severity": "medium",
            "title": "High-complexity files detected",
            "description": "These files have a high density of conditionals, loops, and error "
                            "handling relative to their size. They're good candidates for additional "
                            "test coverage or refactoring into smaller functions.",
            "related_paths": [f["path"] for f in complex_files[:5]],
        })
    total_edges = density["resolved_edge_count"] + density["unresolved_edge_count"]
    if total_edges and density["unresolved_edge_count"] > density["resolved_edge_count"]:
        out.append({
            "severity": "low",
            "title": "Most imports point outside the indexed repository",
            "description": "This is expected for repositories that rely heavily on third-party "
                            "packages, but worth double-checking if you expected more first-party "
                            "modules to resolve within this index.",
            "related_paths": [],
        })
    if not out:
        out.append({
            "severity": "info",
            "title": "No significant issues detected",
            "description": "This repository looks healthy based on the signals currently tracked.",
            "related_paths": [],
        })
    return out


def file_count_cap(metrics: dict) -> int:
    """Bounds the `largest_files` lookup used internally by `recommendations`
    to the actual number of indexed files, so every oversized file is
    considered rather than only the top 10."""
    return max(metrics["file_count"], 1)


def build_health_dashboard(db: Session, repository_id: str) -> dict:
    """Orchestrates the full Repository Health Dashboard payload, computing
    each shared signal once and reusing it across the quality score and
    recommendations rather than recomputing independently."""
    metrics = code_metrics(db, repository_id)
    largest = largest_files(db, repository_id, limit=10)
    complex_files = most_complex_files(db, repository_id, limit=10)
    density = dependency_density(db, repository_id)
    cycles = circular_dependencies(db, repository_id, limit=20)
    dup = duplicate_symbols(db, repository_id, limit=30)
    unused = unused_symbols(db, repository_id, limit=50)
    dead = dead_symbols(db, repository_id, limit=50, unused=unused)
    hotspots = risk_hotspots(db, repository_id, limit=15)

    all_large = [f for f in largest_files(db, repository_id, limit=file_count_cap(metrics))
                 if f["lines_of_code"] > metrics["large_file_threshold"]]

    score = quality_score(
        db, repository_id, metrics=metrics, cycles=cycles, dup=dup, dead=dead, density=density,
    )
    recs = recommendations(
        db, repository_id, metrics=metrics, cycles=cycles, dup=dup, dead=dead, density=density,
        complex_files=complex_files, large=all_large,
    )

    return {
        "repository_id": repository_id,
        "metrics": metrics,
        "largest_files": largest,
        "most_complex_files": complex_files,
        "dependency_density": density,
        "circular_dependencies": cycles,
        "duplicate_symbols": dup,
        "unused_symbols": unused,
        "dead_symbols": dead,
        "hotspots": hotspots,
        "quality_score": score,
        "recommendations": recs,
    }
