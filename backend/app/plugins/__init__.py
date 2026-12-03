"""LogGuardianAI declarative plugin catalogue and strict manifest validation.

This release stores plugin metadata only. It deliberately does not import or
execute third-party code; activation remains fail-closed until an independently
enforced runtime is implemented and security-tested.
"""
from __future__ import annotations

import re
from typing import Any

PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9-]{2,63}$")
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
ALLOWED_CAPABILITIES = frozenset({
    "read_logs", "read_incidents", "read_repository_metadata", "emit_webhook"
})
ALLOWED_EXECUTION_MODES = frozenset({"declarative", "disabled"})
ALLOWED_MANIFEST_KEYS = frozenset({
    "id", "name", "version", "publisher", "execution", "capabilities",
    "permissions", "api_compatibility", "category", "description", "status",
})


def validate_manifest(manifest: Any) -> list[str]:
    """Validate untrusted manifest data without raising on malformed JSON values."""
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ["manifest must be an object"]
    unknown = set(manifest) - ALLOWED_MANIFEST_KEYS
    if unknown:
        errors.append("unsupported manifest fields: " + ", ".join(sorted(str(k) for k in unknown)))

    pid = manifest.get("id")
    if not isinstance(pid, str) or not PLUGIN_ID_RE.fullmatch(pid):
        errors.append("id must match ^[a-z][a-z0-9-]{2,63}$")

    for key, limit in (("name", 120), ("publisher", 120)):
        value = manifest.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            errors.append(f"{key} must be a non-empty string of at most {limit} characters")

    version = manifest.get("version")
    if not isinstance(version, str) or not SEMVER_RE.fullmatch(version):
        errors.append("version must be a valid semantic version (major.minor.patch)")

    execution = manifest.get("execution")
    if execution not in ALLOWED_EXECUTION_MODES:
        errors.append("execution must be declarative or disabled; arbitrary code execution is not supported")

    caps = manifest.get("capabilities", [])
    if (not isinstance(caps, list) or len(caps) > 16
            or any(not isinstance(c, str) or c not in ALLOWED_CAPABILITIES for c in caps)
            or len(set(c for c in caps if isinstance(c, str))) != len(caps)):
        errors.append("capabilities must contain at most 16 unique supported capability strings")

    permissions = manifest.get("permissions", [])
    if (not isinstance(permissions, list) or len(permissions) > 16
            or any(not isinstance(p, str) or not p.strip() or len(p) > 160 for p in permissions)
            or len(set(p for p in permissions if isinstance(p, str))) != len(permissions)):
        errors.append("permissions must contain at most 16 unique non-empty strings of at most 160 characters")

    compatibility = manifest.get("api_compatibility", "v1")
    if compatibility != "v1":
        errors.append("api_compatibility must be v1")

    for key, limit in (("category", 80), ("description", 500), ("status", 40)):
        if key in manifest and (not isinstance(manifest[key], str) or len(manifest[key]) > limit):
            errors.append(f"{key} must be a string of at most {limit} characters")

    return errors


CATALOG = [
 {"id":"github-metadata","name":"GitHub Metadata Connector","version":"1.0.0","publisher":"LogGuardianAI Curated","category":"Developer Tools","description":"Declarative connector listing for repository metadata. External API access is not implemented in this release.","capabilities":["read_repository_metadata"],"permissions":["repository metadata (read-only)"],"execution":"disabled","status":"catalog-only"},
 {"id":"gitlab-metadata","name":"GitLab Metadata Connector","version":"1.0.0","publisher":"LogGuardianAI Curated","category":"Developer Tools","description":"Integration concept and configuration contract. Live GitLab requests are not enabled.","capabilities":["read_repository_metadata"],"permissions":["repository metadata (read-only)"],"execution":"disabled","status":"catalog-only"},
 {"id":"postgres-diagnostics","name":"PostgreSQL Diagnostics","version":"1.0.0","publisher":"LogGuardianAI Curated","category":"Databases","description":"Declarative diagnostic capability listing; connector execution is not enabled.","capabilities":["read_logs"],"permissions":["diagnostic metadata (read-only)"],"execution":"disabled","status":"catalog-only"},
 {"id":"webhook-events","name":"Webhook Event Adapter","version":"1.0.0","publisher":"LogGuardianAI Curated","category":"Automation","description":"Event adapter definition. Delivery and signature handling are not implemented here.","capabilities":["emit_webhook"],"permissions":["outbound webhook (not active)"],"execution":"disabled","status":"catalog-only"},
 {"id":"local-log-analysis","name":"Local Log Analysis Workflow","version":"1.0.0","publisher":"LogGuardianAI Curated","category":"Workflows","description":"Reusable workflow metadata for manual local log triage; does not execute plugin code.","capabilities":["read_logs"],"permissions":["read logs in current organization"],"execution":"declarative","status":"template"},
]
