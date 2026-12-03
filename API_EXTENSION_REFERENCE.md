# API Extension Reference

API prefix `/api/v1/plugins`; standard LogGuardianAI bearer-token authentication is required. `GET /catalog?query=` returns curated catalogue metadata. `GET /installed` returns records for the caller's organization. `POST /install` JSON `{ "plugin_id": "local-log-analysis", "permissions": [] }` registers disabled metadata (admin only; declarative item only). `POST /{id}/disable` and `/uninstall` are admin-only. `POST /{id}/enable` always returns 409 until isolated execution exists. `GET /audit` lists recent org-scoped audit events. No public extension API keys or webhooks are implemented.


---

## Signed-package runtime API (`/api/v1/plugin-runtime`)

Used by the React marketplace. Bearer-token authentication and an organization membership are required on every endpoint. The runtime is
**off by default**: while disabled or unconfigured every endpoint returns **503**. Authorization and tenant isolation are enforced
server-side; "admin" below means role `admin`, `org_admin` or `super_admin`. Package uploads are multipart (`package` file field, max 10 MiB).
Errors use `{"detail": "..."}`; `403` = not allowed, `404` = not found in your organization, `409` = state conflict, `422` = invalid input.

| Method & path | Who | Purpose |
|---|---|---|
| `GET /status` | any | Runtime and isolation-gate status |
| `POST /probe` | admin | Re-run the isolation self-test |
| `GET /overview` | any | Viewer role, isolation gate, installed plugins (verification + execution availability), pending counts; admins also get audit-chain integrity |
| `POST /inspect` | any | Verify an uploaded package and describe what it may do. Stores and installs **nothing** |
| `POST /requests/install` | any | Member install request (fields: `requested_permissions`, `requested_hosts`, `config` as JSON strings) |
| `GET /requests?status=` | any | Admin: all in org; member: own only |
| `POST /requests/{id}/approve` | admin, not the requester | Body `{granted_permissions?, granted_hosts?}`; may grant only a subset of what was requested; package is fully re-verified |
| `POST /requests/{id}/deny` | admin | Body `{note?}` |
| `POST /requests/{id}/cancel` | requester or admin | |
| `POST /install` | admin | Direct install (`granted_permissions`, `granted_hosts`, `config`) |
| `POST /{id}/update` | admin | Same publisher, higher version |
| `GET /installed` / `GET /installed/{id}` | any | List / detail incl. verification re-check, versions, execution availability |
| `PUT /{id}/config` | admin | Body `{config}`; secrets rejected |
| `POST /{id}/enable` / `disable` / `rollback` | admin | `enable` is refused while verification fails or isolation is unverified |
| `DELETE /{id}` | admin | Uninstall |
| `GET /{id}/versions` | any | Version history |
| `GET /{id}/logs` | admin | Execution records |
| `POST /{id}/tools/{tool}/execute` | any organization member | Sandboxed execution. Refused unless the plugin is enabled, its package re-verifies (signature, integrity, trust, revocation) and the isolation gate is verified (otherwise **503 BLOCKED**); tools marked `requires_approval` wait for an administrator's per-run approval |
| `GET /approvals`, `POST /approvals/{id}/approve|deny` | admin | Per-run tool approvals |
| `GET /audit?plugin_id=` | admin | Hash-chained audit events |
| `GET /failures` | admin | Failed executions and refused actions |

Catalogue (metadata only): `GET /api/v1/plugins/catalog?query=&category=` returns entries flagged `entry_type: "metadata-only"`, `executable: false`, `package_verified: false`.
