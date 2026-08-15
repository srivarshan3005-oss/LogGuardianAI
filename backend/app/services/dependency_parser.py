"""
Lightweight, dependency-free import/include/using extraction, used to build
the repository dependency graph. Same documented trade-off as
symbol_extractor.py: regex-based per-language patterns, not a real
module-resolution algorithm (no package.json/tsconfig paths, no Python
sys.path, no Go module graph). Resolution against indexed files is
best-effort — an unresolved import is still recorded (so the graph shows
"this file imports X" even when X isn't one of our indexed files, e.g. a
third-party package), just flagged `resolved=False`.
"""
from __future__ import annotations

import re

# Each entry returns a list of raw import strings (module path, relative
# path, or header name) found in the file content.
_IMPORT_PATTERNS: dict[str, list[re.Pattern]] = {
    "Python": [
        re.compile(r"^\s*import\s+([\w\.]+)", re.MULTILINE),
        re.compile(r"^\s*from\s+([\w\.]+)\s+import", re.MULTILINE),
    ],
    "JavaScript": [
        re.compile(r"""import(?:[^'"]*?)from\s+['"]([^'"]+)['"]"""),
        re.compile(r"""import\s+['"]([^'"]+)['"]"""),
        re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)"""),
    ],
    "TypeScript": [
        re.compile(r"""import(?:[^'"]*?)from\s+['"]([^'"]+)['"]"""),
        re.compile(r"""import\s+['"]([^'"]+)['"]"""),
        re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)"""),
    ],
    "Java": [
        re.compile(r"^\s*import\s+(?:static\s+)?([\w\.]+)\s*;", re.MULTILINE),
    ],
    "Go": [
        re.compile(r'"([^"]+)"'),  # scanned only within import blocks — see _extract_go_imports
    ],
    "Rust": [
        re.compile(r"^\s*(?:pub\s+)?use\s+([\w:{}, ]+?)\s*;", re.MULTILINE),
        re.compile(r"^\s*mod\s+(\w+)\s*;", re.MULTILINE),
    ],
    "Ruby": [
        re.compile(r"""^\s*require(?:_relative)?\s+['"]([^'"]+)['"]""", re.MULTILINE),
    ],
    "C": [
        re.compile(r'^\s*#include\s*[<"]([^>"]+)[>"]', re.MULTILINE),
    ],
    "C++": [
        re.compile(r'^\s*#include\s*[<"]([^>"]+)[>"]', re.MULTILINE),
    ],
    "C#": [
        re.compile(r"^\s*using\s+(?:static\s+)?([\w\.]+)\s*;", re.MULTILINE),
    ],
}


def _extract_go_imports(content: str) -> list[str]:
    imports: list[str] = []
    lines = content.splitlines()
    in_block = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("import (") or stripped == "import(":
            in_block = True
            continue
        if in_block:
            if stripped == ")":
                in_block = False
                continue
            m = re.search(r'"([^"]+)"', stripped)
            if m:
                imports.append(m.group(1))
            continue
        m = re.match(r'^\s*import\s+(?:\w+\s+)?"([^"]+)"', line)
        if m:
            imports.append(m.group(1))
    return imports


def parse_imports(language: str, content: str) -> list[str]:
    """Returns a de-duplicated, order-preserving list of raw import strings."""
    if not content:
        return []

    if language == "Go":
        raw = _extract_go_imports(content)
    else:
        patterns = _IMPORT_PATTERNS.get(language)
        if not patterns:
            return []
        raw = []
        for pattern in patterns:
            for match in pattern.finditer(content):
                raw.append(match.group(1).strip())

    if language == "Rust":
        # `use a::b::{c, d};` — split the brace group into separate leaf imports.
        expanded: list[str] = []
        for item in raw:
            if "{" in item:
                base = item.split("{")[0].rstrip(": ")
                leaves = item[item.index("{") + 1: item.rindex("}")].split(",")
                for leaf in leaves:
                    leaf = leaf.strip()
                    if leaf:
                        expanded.append(f"{base}::{leaf}" if base else leaf)
            else:
                expanded.append(item)
        raw = expanded

    seen: set[str] = set()
    result: list[str] = []
    for item in raw:
        item = item.strip()
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _candidate_paths_python(from_dir: str, module: str) -> list[str]:
    rel = module.replace(".", "/")
    bases = [rel]
    if from_dir:
        bases.append(f"{from_dir}/{rel}")
    out = []
    for base in bases:
        out += [f"{base}.py", f"{base}/__init__.py"]
    return out


def _candidate_paths_js(from_dir: str, module: str) -> list[str]:
    if not module.startswith("."):
        return []  # bare specifiers (npm packages) aren't resolvable against our indexed files
    import posixpath
    base = posixpath.normpath(posixpath.join(from_dir, module))
    exts = ["", ".js", ".jsx", ".ts", ".tsx", "/index.js", "/index.jsx", "/index.ts", "/index.tsx"]
    return [f"{base}{ext}" for ext in exts]


def resolve_import(from_path: str, raw_import: str, indexed_paths: dict) -> tuple[str | None, bool]:
    """
    Best-effort resolution of a raw import string to one of the repository's
    indexed file paths. Returns (resolved_path_or_None, resolved_bool).
    `indexed_paths` is a dict keyed by exact file path (for O(1) lookups).
    """
    from_dir = "/".join(from_path.split("/")[:-1])
    language = None
    lower = from_path.lower()
    if lower.endswith(".py"):
        candidates = _candidate_paths_python(from_dir, raw_import)
    elif lower.endswith((".js", ".jsx", ".ts", ".tsx")):
        candidates = _candidate_paths_js(from_dir, raw_import)
    else:
        candidates = []
        # Fallback for Java/Go/Rust/Ruby/C/C#: match by trailing path segment
        # (e.g. "com.acme.Foo" -> Foo.java, "github.com/x/y/pkg" -> pkg dir files).
        leaf = raw_import.replace(".", "/").replace("::", "/").rstrip("/").split("/")[-1]
        if leaf:
            for path in indexed_paths:
                stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
                if stem == leaf:
                    return path, True
        return None, False

    for candidate in candidates:
        if candidate in indexed_paths:
            return candidate, True
    return None, False
