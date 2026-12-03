# Manifest Specification (starter)
Fields: `id` (lowercase slug, 3–64 chars), `name`, `version`, `publisher`, `execution` (`declarative` or `disabled`), `capabilities` (allow-list: `read_logs`, `read_incidents`, `read_repository_metadata`, `emit_webhook`), and `permissions` (string list). Unknown capabilities are rejected. The current schema is intentionally narrow; no executable entrypoint, scripts, host command, arbitrary network, or secret references are accepted.
See `backend/app/plugins/manifest.example.json`.

---

## Manifest schema v2 (strict, used by signed packages)

A manifest with `"schema_version": 2` is validated by `app/plugins/manifest_v2.py`; a manifest **without**
`schema_version` is a legacy v1 manifest and is validated exactly as before (backward compatible). Legacy v1
manifests remain valid for the metadata catalogue but **cannot be packaged or signed**, because their
`permissions` are free text.

Required: `schema_version` (integer 2), `id`, `name`, `version` (SemVer, build metadata allowed), `publisher`
(`{id, name}`), `description`, `execution` (`{mode}`), `capabilities`, `permissions`, `compatibility`
(`{platform_api: "v1", min_platform_version?}`).
Optional: `category`, `license`, `homepage` (https only, no credentials), `entrypoint`, `config_schema`,
`dependencies`, `tools`, `events`.

Rules enforced: unknown fields rejected; permissions are structured (`{name, reason, hosts?}`) from a fixed
allow-list; each capability requires its matching permission; `network:egress` requires 1-8 explicit lowercase DNS
hosts (no wildcards or IP literals); tools require `tool_provider`, events require `event_subscriber`; tool
permissions must be a subset of declared permissions and tools with side-effect permissions
(`webhook:emit`, `network:egress`, `filesystem:workspace`) must set `requires_approval: true`; schemas are a
restricted subset (top-level object, scalar or array-of-scalar properties, secrets may not have defaults);
`execution.mode` is `disabled`, `declarative` or `sandboxed`. **`sandboxed` is a declaration only and does not
enable execution.** `disabled` forbids capabilities/permissions. Sandboxed plugins must declare a runtime,
an entrypoint that exists in the package, and resource limits within fixed ceilings.

Semver fix: the v1 validator's pattern previously rejected valid `1.0.0+build.5` and accepted `1.0.0\build`;
this was corrected in this release (see `AUDIT_AND_REPAIR_REPORT.md`).
