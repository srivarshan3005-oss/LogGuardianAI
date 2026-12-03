"""
Pre-send redaction: strips likely credentials/secrets from any content before
it is sent to an external AI provider. Regex-based for Phase 1 — deliberately
dependency-light so this ships now rather than waiting on evaluating a
heavier NLP-based PII/secret-detection library; that evaluation is exactly
the kind of task Phase 2's AI Secret Leak Scanner will revisit with more
sophistication, reusing this module as its starting point rather than
duplicating detection logic.
"""
from __future__ import annotations

import re

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("generic_api_key", re.compile(r"(?i)(api[_-]?key|secret[_-]?key)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}['\"]?")),
    ("bearer_token", re.compile(r"(?i)bearer\s+[A-Za-z0-9_\-.]{16,}")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----")),
    ("password_field", re.compile(r"(?i)password\s*[:=]\s*['\"]?[^\s'\"]{4,}['\"]?")),
]


def redact(text: str) -> tuple[str, list[str]]:
    """Returns (redacted_text, list_of_redaction_kinds_applied). Never
    raises; a regex miss just means that pattern isn't found — it's a
    best-effort filter, not a compliance guarantee, and is documented as
    such in docs/ARCHITECTURE_AI_LAYER.md."""
    applied: list[str] = []
    redacted = text
    for kind, pattern in _PATTERNS:
        if pattern.search(redacted):
            applied.append(kind)
            redacted = pattern.sub(f"[REDACTED:{kind}]", redacted)
    return redacted, applied
