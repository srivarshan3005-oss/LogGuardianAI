# Plugin Marketplace Guide

The marketplace is the **Plugin marketplace** page of the web app (sidebar → Operations → *Plugin marketplace*, route `/marketplace`).
It is a front end for two separate backend areas. Knowing which is which matters for security:

| Kind | Where it comes from | Installable? | Executable? |
|---|---|---|---|
| **Catalogue entry** ("metadata only") | Curated declarations in `backend/app/plugins/__init__.py`, served by `GET /api/v1/plugins/catalog` | **No** | **Never.** Not signed, not a package. The UI shows no install/enable control for them. |
| **Signed package** (`.lgpkg`) | A file you upload; verified by the runtime (`/api/v1/plugin-runtime`) | Yes, if it passes every check | Only inside a verified isolation sandbox, and only if the package declares `execution.mode = sandboxed`. |

There is no remote marketplace, publisher account system, ratings, or download service. Everything is local and costs nothing.

## Prerequisites (runtime is OFF by default)

Installing or inspecting packages requires the signed-package runtime to be enabled and configured (see `PLUGIN_RUNTIME_ARCHITECTURE.md`):

```
LG_PLUGIN_RUNTIME_ENABLED=true
LG_PLUGIN_TRUST_STORE=/path/to/trust-store.json        # who may publish
LG_PLUGIN_REVOCATIONS=/path/to/revocations.json        # signed revocation list
LG_PLUGIN_DATA_DIR=./plugin_runtime_data               # optional
```

If the runtime is off or unconfigured, the API answers HTTP 503 and every marketplace page shows a red **"Plugin runtime BLOCKED"**
banner; nothing can be installed or run. If the runtime is on but this host cannot establish the isolation boundary, an amber
**"Execution BLOCKED"** banner is shown, plugins can be reviewed but cannot run, and *Enable* is refused by the server.
Check a host with `cd backend && python scripts/verify_plugin_runtime.py`.

## Who can do what

The UI mirrors the server's decision (`overview.viewer.can_administer`); the server enforces it regardless of what the UI shows.

| Action | Member | Administrator |
|---|---|---|
| Browse catalogue, inspect a package, view installed plugins and their verification | yes | yes |
| Request an install | yes | (installs directly) |
| See install requests | own only | all in the organization |
| Approve / deny a request | no | yes, **never your own request** |
| Cancel a request | own | any |
| Install, update, configure, enable, disable, roll back, uninstall | no | yes |
| Execution logs, audit trail, security view | no | yes |
| Approve / deny a plugin **tool call** that requires approval | no | yes (see note below) |

All data is scoped to the caller's organization; one organization can never see or affect another's plugins, requests or audit trail.

## Pages

* **Browse** – runtime/isolation banner, search and category filter (processed by the server), catalogue cards labelled *metadata only*, and a summary of installed plugins.
* **Catalogue detail** – declared capabilities/permissions and a security statement: no package, nothing verified, cannot be installed or run.
* **Install a package** – upload a `.lgpkg`, then:
  1. *Inspect* verifies it without storing or running it and shows each of six stages (archive safety, manifest validity, SHA-256 integrity, publisher/key trust, Ed25519 signature, revocation status). A failed stage is shown as failed and later stages as *not evaluated*; the UI never infers a pass.
  2. Review the manifest: tools, declared permissions (sensitive ones flagged), dependencies (informational only, not enforced), compatibility, execution mode.
  3. Choose which permissions (and hostnames for `network:egress`) to grant. **Nothing is pre-selected.** Fill in configuration if the plugin has a schema.
  4. Members *Submit install request*; administrators *Install plugin* (or *Update plugin* for a newer version from the same publisher). Success is shown only after the server confirms, with the status the server reports.
  Packages that fail verification, are revoked, or are metadata-only (`execution.mode` ≠ `sandboxed`) show their blockers and offer **no** install action.
* **Requests** – list with status filter. Administrators review requested permissions, may grant fewer, approve or deny (with a note). An administrator cannot approve their own request (server-enforced; the UI explains instead of offering the button). Requests expire after 7 days. Only one request per plugin can be pending at a time (the server refuses a second one).
* **Installed** – every installed plugin with enabled/disabled status, package verification status and whether it can run (with the reasons it cannot).
* **Plugin detail** (tabs, arrow-key navigable): *Overview & security* (re-verified on every view), *Configure*, *Versions*, *Execution logs* and *Audit* (administrators). Administrators also get **Enable/Disable**, **Roll back** (confirmation), **Update** (inspect first, then confirm) and **Uninstall** (confirmation).
* **Security & audit** (administrators) – audit hash-chain integrity, **tool-call approvals**, refusals and failed executions, and the organization audit trail.
  *Tool-call approvals*: a tool whose manifest says `requires_approval` does not run until an administrator approves **that exact call** (same plugin version, package hash and input hash). Approvals are single-use and expire after 10 minutes (`APPROVAL_TTL_SECONDS = 600`). The panel lists pending/decided approvals; *Approve* asks for confirmation; *Deny* is immediate. Only human administrators can decide (agents are refused by the server). Note: the server does **not** forbid an administrator from approving a tool call that they themselves requested (unlike install requests, where self-approval is refused).

## What happens to a plugin's status

* **Install** (direct or via approved request) leaves the plugin **disabled**. Open it and press *Enable*: the server re-verifies the package (signature, integrity, trust, revocation) and checks the isolation gate; if either fails the action is refused and the UI shows the server's message.
* **Update** and **Rollback** also leave the plugin **disabled** ("re-enable to run"). Rollback clears the rollback target, so a second rollback is not offered.
* The UI reports only the status the server returns, and says explicitly when the plugin is not running.

## Configuration

Forms are generated from the plugin's declared `config_schema` (string, integer, number, boolean, enum, array of scalars) and validated by the server.
Properties marked `secret` are **not supported**: the runtime has no encrypted secret storage, so the UI shows them as unconfigurable and the server rejects them.
Non-secret configuration values are visible to organization members on the plugin detail page; do not put confidential data in them.

## Live verification (optional, repeatable)

`scripts/live_marketplace_check.sh` starts the real backend (PostgreSQL, runtime enabled, real sandbox), builds keys, a trust store, a revocation list and signed packages with the documented CLI, and then drives the full lifecycle through the frontend's own service layer: inspection (metadata-only, unsigned and executable packages), member request, non-admin and self-approval refusals, a second administrator's approval, enable through the real isolation gate, tool-call approval and sandboxed execution (single-use approval), update, rollback, audit-chain integrity, then a signed revocation of the publisher key (installed plugin flagged revoked, cannot be enabled, new packages blocked) and uninstall.

```bash
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt -r requirements-dev.txt
cd ../frontend && npm ci && cd ..
PGPASSWORD=<postgres password> ./scripts/live_marketplace_check.sh      # needs PostgreSQL; creates/drops database logguardian_live
```
The script is Linux-only (the sandbox needs Linux namespaces). It exits non-zero on any failure and prints "LIVE CHECK: PASS" on success.

## What is not available (known limitations)

See `STEP3_ACCEPTANCE_MATRIX.md`. In short: no remote registry or ratings; **no UI to run a plugin tool** (the API exists: `POST /{id}/tools/{tool}/execute`; approving tool calls *is* in the UI); dependencies are not resolved; secrets unsupported; Linux namespaces + seccomp is the only isolation backend (Windows requires WSL2); no Docker/Podman backend.
