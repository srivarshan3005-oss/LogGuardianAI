"""
Lightweight data classification: tags outbound content before it's eligible
to be sent anywhere, so the redactor and audit trail both know what kind of
content passed through. Deliberately simple pattern-based classification for
Phase 1 — not a machine-learning classifier — sufficient to support the
governance decisions this phase needs (was anything sensitive detected?).
"""
from __future__ import annotations

import re

_CODE_HINTS = re.compile(r"(def |class |function |import |=>|;\s*$|\{|\})", re.MULTILINE)
_SECRET_HINTS = re.compile(
    r"(api[_-]?key|secret|password|token|authorization|bearer)\s*[:=]",
    re.IGNORECASE,
)
_PII_HINTS = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.-]+|\b\d{3}-\d{2}-\d{4}\b"  # email or SSN-shaped
)


def classify(text: str) -> list[str]:
    """Returns a list of tags describing the content, e.g.
    ["log", "secret_suspected"]. Always includes at least one tag."""
    tags: list[str] = []
    if _SECRET_HINTS.search(text):
        tags.append("secret_suspected")
    if _PII_HINTS.search(text):
        tags.append("pii_suspected")
    if _CODE_HINTS.search(text):
        tags.append("code")
    if not tags:
        tags.append("log")
    return tags
