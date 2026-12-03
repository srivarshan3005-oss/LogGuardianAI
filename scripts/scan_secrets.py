#!/usr/bin/env python3
"""Scan the project tree for committed secrets. Standard library only.

    python scripts/scan_secrets.py [root]

Fails (exit 1) on a secret-looking value in any NON-test file. Matches inside test files are listed as informational fixtures
(the suite deliberately contains fake keys to prove they are redacted). Also fails if a real `.env` is not git-ignored.
This is a pattern scan, not a replacement for a dedicated tool such as gitleaks; it only looks at the files on disk.
"""
from __future__ import annotations

import pathlib
import re
import sys

PATTERNS = {
    "AWS access key id": r"AKIA[0-9A-Z]{16}",
    "private key block": r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----",
    "GitHub token": r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}",
    "OpenAI-style key": r"\bsk-[A-Za-z0-9]{32,}",
    "Anthropic-style key": r"\bsk-ant-[A-Za-z0-9_-]{20,}",
    "Google API key": r"AIza[0-9A-Za-z_-]{35}",
    "Slack token": r"xox[baprs]-[A-Za-z0-9-]{10,}",
    "JWT": r"eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}",
    "password/secret literal": r"(?i)(?:secret|password|passwd|api_?key|token)[A-Za-z0-9_]*\s*[:=]\s*['\"][^'\"\s${<>{}]{12,}['\"]",
}
SKIP_DIRS = {".git", "node_modules", ".venv", "dist", "__pycache__", "logs", ".run", "reports", "data", ".pytest_cache"}
TEXT_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".env", ".md", ".ps1", ".bat",
            ".sh", ".txt", ".html", ".css", ".example", ".conf", ".mjs"}
PLACEHOLDER = re.compile(r"(?i)change.?me|replace.?with|your[-_ ]|example|placeholder|dummy|fake|xxxx|<[^>]+>|test|sample|not.?a.?real")


# The documented local-development PostgreSQL password (also in .env.example and tests/conftest.py); not a deployable secret.
KNOWN_DEV_VALUES = {"logguardian_dev"}


def looks_like_credential(match_text: str) -> bool:
    """Generic name=value rule only: ignore identifiers, URL paths and the documented dev password.

    A credential-like literal contains a digit or both upper- and lower-case letters. Trade-off, stated plainly: a real secret that is
    all lowercase letters is not caught by THIS rule (the provider-specific patterns above still are). Use gitleaks for depth.
    """
    m = re.search(r"['\"]([^'\"]+)['\"]\s*$", match_text)
    value = m.group(1) if m else match_text
    if value in KNOWN_DEV_VALUES or value.startswith(("/", "http://", "https://", "./", "../")):
        return False
    return any(c.isdigit() for c in value) or (any(c.isupper() for c in value) and any(c.islower() for c in value))


def is_test_path(p: pathlib.Path) -> bool:
    parts = {x.lower() for x in p.parts}
    return bool(parts & {"tests", "__tests__", "test", "fixtures"}) or p.name.startswith("test_") or ".test." in p.name


def scan(root: pathlib.Path):
    findings, fixtures = [], []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or SKIP_DIRS & set(p.relative_to(root).parts):
            continue
        if p.suffix.lower() not in TEXT_EXT and p.name not in {".env.example", ".gitignore"}:
            continue
        if p.name == ".env":      # a real local .env is expected to hold secrets; its ignore status is checked separately
            continue
        try:
            text = p.read_text("utf-8", "ignore")
        except OSError:
            continue
        for ln, line in enumerate(text.splitlines(), 1):
            for label, pat in PATTERNS.items():
                m = re.search(pat, line)
                if not m or PLACEHOLDER.search(m.group(0)) or PLACEHOLDER.search(line):
                    continue
                if label == "password/secret literal" and not looks_like_credential(m.group(0)):
                    continue
                item = f"{p.relative_to(root)}:{ln}  {label}"
                (fixtures if is_test_path(p) else findings).append(item)
    return findings, fixtures


def env_ignored(root: pathlib.Path) -> list[str]:
    problems = []
    gi = root / ".gitignore"
    text = gi.read_text("utf-8", "ignore") if gi.exists() else ""
    if not re.search(r"(?m)^\s*\.env\s*$|^\s*\*\*/\.env\s*$|^\s*backend/\.env\s*$", text):
        problems.append(".gitignore does not ignore .env")
    return problems


def main(argv: list[str]) -> int:
    root = pathlib.Path(argv[0]).resolve() if argv else pathlib.Path(__file__).resolve().parents[1]
    findings, fixtures = scan(root)
    findings += env_ignored(root)
    print(f"scanned {root}")
    print(f"informational: {len(fixtures)} secret-looking value(s) inside test files (expected fake fixtures)")
    if findings:
        print(f"FAIL: {len(findings)} finding(s):")
        for f in findings:
            print("  " + f)
        return 1
    print("OK: no secret-looking values outside test files; .env is git-ignored")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
