"""
Repository Diff Engine (Phase 2 cont.). Compares any two refs of a
connected repository — branch names, tags, or commit SHAs — which covers
"compare commits", "compare branches", and "compare snapshots" uniformly
(a "snapshot" is just the repository's state at a given ref). File-level
diffing (added/removed/modified/renamed, +/- counts, unified patch) is
computed by GitHub's own compare endpoint and reused as-is rather than
re-implemented (see app/integrations/github.py::fetch_compare). This module
adds the layer GitHub doesn't provide: symbol-level, dependency-level,
call-level, semantic, and API-impact diffing, built by re-running the same
lightweight extractors sync already uses (symbol_extractor, dependency_parser,
call_graph_builder, semantic_search) against the file content at each side
of the diff.

Deep, content-level diffing is bounded to `deep_limit` changed files (the
file-level list from GitHub is unbounded up to MAX_DIFF_FILES) to keep a
single diff request within a normal request timeout for large diffs — same
bounded-cost philosophy as repository_sync.py.
"""
from __future__ import annotations

from collections import defaultdict

from app.integrations import github
from app.models import Repository
from app.services import call_graph_builder
from app.services.dependency_parser import parse_imports
from app.services.semantic_search import build_vector, cosine_similarity
from app.services.symbol_extractor import extract_symbols

DEFAULT_DEEP_LIMIT = 40
MAX_DEEP_LIMIT = 100
_CONTENT_SIZE_CAP = github.MAX_FILE_CONTENT_BYTES
_SEMANTIC_CHANGE_THRESHOLD = 0.75  # below this cosine similarity, a same-status-modified file is flagged
_DEEP_DIVE_STATUSES = ("added", "removed", "modified", "renamed", "changed")


def _call_names(language: str, content: str) -> set[str]:
    """Distinct call-site names referenced in `content` (bare function/method
    names appearing as `name(`), excluding language keywords. A lexical
    per-file approximation — same trade-off as call_graph_builder.py — used
    here to diff "what does this file call" between two versions without
    needing a full repo-wide symbol index for both refs."""
    if not content or language not in call_graph_builder._SUPPORTED_LANGUAGES:
        return set()
    keywords = call_graph_builder._KEYWORDS.get(language, set())
    return {
        m.group(1) for m in call_graph_builder._CALL_RE.finditer(content)
        if m.group(1) not in keywords
    }


def _symbol_diff(base_content: str | None, head_content: str | None, language: str) -> list[dict]:
    """Added/removed/modified declarations between two versions of a file,
    keyed by (name, kind). If a name+kind repeats within one version
    (overloads/duplicates), only the last extracted declaration is compared
    — a documented simplification, consistent with symbol_extractor's own
    "not a full AST" scope."""
    base_syms = {(s["name"], s["kind"]): s for s in extract_symbols(language, base_content or "")}
    head_syms = {(s["name"], s["kind"]): s for s in extract_symbols(language, head_content or "")}

    entries = []
    for key in sorted(set(base_syms) | set(head_syms)):
        name, kind = key
        b, h = base_syms.get(key), head_syms.get(key)
        if b and not h:
            entries.append({"name": name, "kind": kind, "change": "removed",
                             "before_signature": b["signature"], "after_signature": None,
                             "before_line": b["line_number"], "after_line": None})
        elif h and not b:
            entries.append({"name": name, "kind": kind, "change": "added",
                             "before_signature": None, "after_signature": h["signature"],
                             "before_line": None, "after_line": h["line_number"]})
        elif b["signature"] != h["signature"] or b["line_number"] != h["line_number"]:
            entries.append({"name": name, "kind": kind, "change": "modified",
                             "before_signature": b["signature"], "after_signature": h["signature"],
                             "before_line": b["line_number"], "after_line": h["line_number"]})
    return entries


def _dependency_diff(base_content: str | None, head_content: str | None, language: str) -> dict:
    base_imports = set(parse_imports(language, base_content or ""))
    head_imports = set(parse_imports(language, head_content or ""))
    return {"added": sorted(head_imports - base_imports), "removed": sorted(base_imports - head_imports)}


def _call_diff(base_content: str | None, head_content: str | None, language: str) -> dict:
    base_calls = _call_names(language, base_content or "")
    head_calls = _call_names(language, head_content or "")
    return {"added": sorted(head_calls - base_calls), "removed": sorted(base_calls - head_calls)}


def _semantic_similarity(base_content: str | None, head_content: str | None) -> float | None:
    """Cosine similarity between the two versions' hashed bag-of-words
    vectors (see semantic_search.py) — None when one side doesn't exist
    (added/removed files have no "before"/"after" to compare)."""
    if base_content is None or head_content is None:
        return None
    vec_a, norm_a = build_vector(base_content)
    vec_b, norm_b = build_vector(head_content)
    if norm_a == 0 and norm_b == 0:
        return 1.0
    return round(cosine_similarity(vec_a, norm_a, vec_b, norm_b), 4)


def _api_impact(path: str, symbol_diff: list[dict]) -> list[dict]:
    """Public-looking (non-underscore-prefixed) function/method/class
    declarations that were removed or had their signature change —
    candidate breaking changes for anything calling this file. Heuristic,
    not a real semver/compatibility checker."""
    out = []
    for entry in symbol_diff:
        if entry["kind"] not in ("function", "method", "class") or entry["name"].startswith("_"):
            continue
        if entry["change"] == "removed":
            out.append({"path": path, "name": entry["name"], "kind": entry["kind"], "change": "removed",
                        "note": "Public symbol removed — anything calling it will break."})
        elif entry["change"] == "modified" and entry["before_signature"] != entry["after_signature"]:
            out.append({"path": path, "name": entry["name"], "kind": entry["kind"], "change": "modified",
                        "note": "Signature changed — verify existing callers still match."})
    return out


def _truncate(content: str | None) -> str | None:
    if content is not None and len(content) > _CONTENT_SIZE_CAP:
        return content[:_CONTENT_SIZE_CAP]
    return content


async def list_branches(repo: Repository) -> list[dict]:
    """Branches available for the diff engine's base/head selectors."""
    return await github.fetch_branches(repo.owner, repo.name)


async def list_recent_commits(repo: Repository, branch: str | None = None) -> list[dict]:
    """Recent commits on a branch for the diff engine's commit selector."""
    return await github.fetch_recent_commits(repo.owner, repo.name, branch or repo.default_branch)


async def compare(repo: Repository, base: str, head: str, deep_limit: int = DEFAULT_DEEP_LIMIT) -> dict:
    """Full repository diff between `base` and `head` (each may be a branch
    name, tag, or commit SHA). Returns file-level changes for every changed
    file, plus a deep content-level diff (symbols, dependencies, calls,
    semantic similarity, API impact) for up to `deep_limit` of them."""
    deep_limit = max(1, min(deep_limit, MAX_DEEP_LIMIT))
    raw = await github.fetch_compare(repo.owner, repo.name, base, head)
    files = raw["files"]

    status_breakdown: dict[str, int] = defaultdict(int)
    total_additions = total_deletions = 0
    for f in files:
        status_breakdown[f["status"]] += 1
        total_additions += f["additions"]
        total_deletions += f["deletions"]

    metrics = {
        "files_changed": len(files),
        "files_added": status_breakdown.get("added", 0),
        "files_removed": status_breakdown.get("removed", 0),
        "files_modified": status_breakdown.get("modified", 0) + status_breakdown.get("changed", 0),
        "files_renamed": status_breakdown.get("renamed", 0),
        "total_additions": total_additions,
        "total_deletions": total_deletions,
        "net_line_change": total_additions - total_deletions,
    }

    deep_dive_candidates = [
        f for f in files if github.is_text_file(f["path"]) and f["status"] in _DEEP_DIVE_STATUSES
    ][:deep_limit]

    file_diffs = []
    api_impact = []
    for f in deep_dive_candidates:
        language = github.detect_language(f["path"])
        base_path = f.get("previous_path") or f["path"]

        base_content = None
        if f["status"] != "added":
            base_content = _truncate(await github.fetch_file_content_at_ref(repo.owner, repo.name, base_path, base))

        head_content = None
        if f["status"] != "removed":
            head_content = _truncate(await github.fetch_file_content_at_ref(repo.owner, repo.name, f["path"], head))

        symbol_diff = _symbol_diff(base_content, head_content, language)
        similarity = _semantic_similarity(base_content, head_content)
        item_api_impact = _api_impact(f["path"], symbol_diff)
        api_impact.extend(item_api_impact)

        file_diffs.append({
            "path": f["path"], "previous_path": f.get("previous_path"), "language": language,
            "status": f["status"], "patch": f.get("patch"),
            "base_content": base_content, "head_content": head_content,
            "symbol_diff": symbol_diff,
            "dependency_diff": _dependency_diff(base_content, head_content, language),
            "call_diff": _call_diff(base_content, head_content, language),
            "semantic_similarity": similarity,
            "significant_semantic_change": bool(
                similarity is not None and similarity < _SEMANTIC_CHANGE_THRESHOLD and f["status"] == "modified"
            ),
        })

    result = {
        "repository_id": repo.id, "base": base, "head": head,
        "status": raw["status"], "ahead_by": raw["ahead_by"], "behind_by": raw["behind_by"],
        "total_commits": raw["total_commits"],
        "metrics": metrics,
        "status_breakdown": dict(status_breakdown),
        "files": files,
        "file_diffs": file_diffs,
        "api_impact": api_impact,
        "truncated": bool(raw["truncated"] or len(deep_dive_candidates) < len(
            [f for f in files if github.is_text_file(f["path"]) and f["status"] in _DEEP_DIVE_STATUSES]
        )),
    }
    result["ai_summary"] = summarize(result)
    return result


def summarize(diff: dict) -> dict:
    """
    Deterministic "AI change summary" built entirely from the structured
    diff data above — a natural-language rollup of what changed, not a
    call to an external LLM (consistent with code_intelligence.py's
    heuristic explain_code/summarize_file: no AI provider key required,
    and every sentence traces back to a specific counted signal rather
    than free-form generation).
    """
    metrics = diff["metrics"]
    if metrics["files_changed"] == 0:
        return {"summary": f"No differences between {diff['base']} and {diff['head']}.",
                "highlights": [], "risk_level": "none"}

    bits = [
        f"{metrics['files_changed']} file{'s' if metrics['files_changed'] != 1 else ''} changed "
        f"between {diff['base']} and {diff['head']} "
        f"(+{metrics['total_additions']}/-{metrics['total_deletions']} lines)."
    ]
    status_parts = []
    if metrics["files_added"]:
        status_parts.append(f"{metrics['files_added']} added")
    if metrics["files_removed"]:
        status_parts.append(f"{metrics['files_removed']} removed")
    if metrics["files_modified"]:
        status_parts.append(f"{metrics['files_modified']} modified")
    if metrics["files_renamed"]:
        status_parts.append(f"{metrics['files_renamed']} renamed")
    if status_parts:
        bits.append(", ".join(status_parts) + ".")

    symbols_added = sum(1 for fd in diff["file_diffs"] for s in fd["symbol_diff"] if s["change"] == "added")
    symbols_removed = sum(1 for fd in diff["file_diffs"] for s in fd["symbol_diff"] if s["change"] == "removed")
    symbols_modified = sum(1 for fd in diff["file_diffs"] for s in fd["symbol_diff"] if s["change"] == "modified")
    if symbols_added or symbols_removed or symbols_modified:
        bits.append(
            f"{symbols_added} symbol(s) added, {symbols_removed} removed, {symbols_modified} modified."
        )

    dep_changes = sum(
        len(fd["dependency_diff"]["added"]) + len(fd["dependency_diff"]["removed"]) for fd in diff["file_diffs"]
    )
    if dep_changes:
        bits.append(f"{dep_changes} dependency import change(s) detected across the diffed files.")

    semantic_flags = sum(1 for fd in diff["file_diffs"] if fd["significant_semantic_change"])
    if semantic_flags:
        bits.append(
            f"{semantic_flags} file(s) changed substantially in content despite being marked \"modified\" "
            "(low content similarity between versions)."
        )

    highlights = []
    if diff["api_impact"]:
        highlights.append(
            f"{len(diff['api_impact'])} potential API-breaking change(s): " +
            ", ".join(f"{i['name']} ({i['path']})" for i in diff["api_impact"][:5]) +
            ("..." if len(diff["api_impact"]) > 5 else "")
        )
    if metrics["files_removed"]:
        removed_paths = [f["path"] for f in diff["files"] if f["status"] == "removed"][:5]
        if removed_paths:
            highlights.append("Removed: " + ", ".join(removed_paths) +
                               ("..." if metrics["files_removed"] > 5 else ""))

    if diff["api_impact"] or metrics["files_removed"] > 0:
        risk_level = "high"
    elif semantic_flags or metrics["files_modified"] > 10:
        risk_level = "medium"
    else:
        risk_level = "low"

    return {"summary": " ".join(bits), "highlights": highlights, "risk_level": risk_level}
