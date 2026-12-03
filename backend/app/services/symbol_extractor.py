"""
Lightweight, dependency-free symbol extraction: function/class/method
declarations, via per-language regex patterns. Not a full AST parse (no
tree-sitter/language-server dependency) — a documented, honest trade-off:
fast, zero-dependency, covers common declaration syntax, but will miss
unusual formatting (e.g. multi-line signatures) and doesn't resolve
types/references/call sites. Good enough for "jump to this function's
declaration across the repo," not a substitute for a real language server.
"""
from __future__ import annotations

import re

# Each pattern captures the symbol name in group 1. Patterns are checked in
# order per line; the first match for a language wins.
_PATTERNS: dict[str, list[tuple[str, re.Pattern]]] = {
    "Python": [
        ("class", re.compile(r"^\s*class\s+(\w+)")),
        ("function", re.compile(r"^\s*(?:async\s+)?def\s+(\w+)")),
    ],
    "JavaScript": [
        ("class", re.compile(r"^\s*(?:export\s+)?class\s+(\w+)")),
        ("function", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)")),
        ("function", re.compile(r"^\s*(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\(?.*\)?\s*=>")),
    ],
    "TypeScript": [
        ("class", re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+(\w+)")),
        ("function", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)")),
        ("function", re.compile(r"^\s*(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\(?.*\)?\s*=>")),
        ("interface", re.compile(r"^\s*(?:export\s+)?interface\s+(\w+)")),
    ],
    "Java": [
        ("class", re.compile(r"^\s*(?:public|private|protected)?\s*(?:abstract\s+)?class\s+(\w+)")),
        ("method", re.compile(r"^\s*(?:public|private|protected)\s+(?:static\s+)?[\w<>\[\]]+\s+(\w+)\s*\(")),
    ],
    "Go": [
        ("function", re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?(\w+)")),
        ("class", re.compile(r"^\s*type\s+(\w+)\s+struct")),
    ],
    "Rust": [
        ("function", re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+(\w+)")),
        ("class", re.compile(r"^\s*(?:pub\s+)?struct\s+(\w+)")),
    ],
    "Ruby": [
        ("class", re.compile(r"^\s*class\s+(\w+)")),
        ("function", re.compile(r"^\s*def\s+(\w+)")),
    ],
}


def extract_symbols(language: str, content: str) -> list[dict]:
    """Returns a list of {name, kind, line_number, signature} dicts."""
    patterns = _PATTERNS.get(language)
    if not patterns or not content:
        return []

    symbols = []
    for i, line in enumerate(content.splitlines(), start=1):
        for kind, pattern in patterns:
            match = pattern.match(line)
            if match:
                symbols.append({
                    "name": match.group(1),
                    "kind": kind,
                    "line_number": i,
                    "signature": line.strip()[:200],
                })
                break  # one symbol per line
    return symbols
