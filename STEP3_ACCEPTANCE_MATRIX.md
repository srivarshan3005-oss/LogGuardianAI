# Step 3 Acceptance Matrix — Plugin Marketplace and Management UI

Statuses: PASS · FAIL · BLOCKED · NOT IMPLEMENTED · NOT VERIFIED. Evidence references `STEP3_TEST_REPORT.md`.

## Required UI (task §5)

| # | Requirement | Status | Evidence / note |
|---|---|---|---|
| 1 | Marketplace home and overview | PASS | `/marketplace` Browse page: runtime/isolation banner, catalogue, install CTA, installed summary (`marketplace.test.jsx`) |
| 2 | Search, categories, filtering | PASS | Server-side `query`/`category` params; empty and error states tested |
| 3 | Plugin details page | PASS | Catalogue detail (metadata-only) and installed-plugin detail |
| 4 | Package inspection and security information | PASS | Six verification stages shown exactly as reported; failed stage ⇒ later "not evaluated"; revoked flag; SHA-256, key id, publisher |
| 5 | Installation request and approval interface | PASS | Install page (member request / admin install); Requests page (approve with fewer permissions, deny with note, cancel) |
| 6 | Installed plugins management | PASS | Installed list + detail with execution-availability reasons |
| 7 | Configure plugin settings | PASS | Schema-driven form; typed values; secret fields not offered; admin-only |
| 8 | Enable / disable | PASS | Server-reported status shown; refusal shown as error only |
| 9 | Update and rollback | PASS | Update: inspect → grant → confirm; rollback: confirm, disabled with no previous version |
| 10 | Uninstall with confirmation | PASS | Confirmation dialog; API only called after confirm (tested) |
| 11 | Version history and logs | PASS | Versions tab (active/previous marked), Execution logs tab (admin) |
| 12 | Security and audit views | PASS | Security & audit page (hash-chain integrity, **tool-call approvals**, refusals, failures, org audit trail); per-plugin Audit tab |
| 13 | Loading, empty, success, error states | PASS | Present on every data view; success only after server 2xx |
| — | Responsive layout (desktop and mobile) | NOT VERIFIED | Tailwind responsive classes (`sm:`/`lg:` grids, scrolling tables/tabs); never inspected in a browser |
| — | Accessible controls and keyboard navigation | PASS (markup level) | axe-core on all views (11 tests), labelled controls, roving-tabindex tabs with arrow keys, accessible confirm dialog. Colour contrast NOT VERIFIED; real screen-reader testing NOT VERIFIED |
| — | Consistent design, light/dark | NOT VERIFIED | Reuses existing Card/EmptyState/ErrorState/LoadingState/ConfirmDialog and the dark utility palette used by other pages; light-theme appearance not inspected |
| — | Real backend integration, correct role-based UI | PASS | Contract tests pin every consumed field; **live run** of the real service layer against a real backend (`scripts/live_marketplace_check.sh`); UI role gating from `overview.viewer.can_administer`, server re-enforces. Real-browser run: NOT VERIFIED |

## Backend marketplace (task §4)

| Requirement | Status | Evidence |
|---|---|---|
| Overview, catalogue, inspection/validation | PASS | `test_plugin_marketplace_api.py` (53) |
| Install requests; approve/deny; **no self-approval** | PASS | same; UI additionally hides the approve button on own requests |
| Org isolation and RBAC | PASS | Two-organization tests; every protected endpoint requires auth |
| Secure configuration | PASS (with limit) | Schema-validated; secrets refused (no encrypted store) — secret config **NOT IMPLEMENTED** |
| Install/enable/disable/update/rollback/uninstall | PASS | Full lifecycle test with audit assertions; live run. Install, update and rollback leave a plugin disabled; the UI says so |
| Version history, execution logs, audit/security events | PASS | Hash-chained audit, chain integrity reported |
| Signature (Ed25519), SHA-256 integrity, trust, revocation | PASS | 188 Step-1 tests + inspect/install failure-path tests |
| Fail closed (invalid, untrusted, revoked, unsafe) | PASS | No install action offered; server refuses |
| Metadata-only entries non-executable | PASS | `executable:false`, `package_verified:false`; runtime refuses non-`sandboxed` packages |
| No arbitrary host execution | PASS | Runs only in verified Linux namespaces + seccomp sandbox |
| Secure isolation unavailable ⇒ BLOCKED | PASS | Gate shown in UI; execute returns 503 BLOCKED (tested with an unverified gate) |

## Security (task §6)

| Control | Status |
|---|---|
| Ed25519 signatures, SHA-256 integrity, trust store, revocation (fresh, signed, anti-rollback list on every call) | PASS — unchanged and not bypassed |
| Permission validation (grants ⊆ declared; approval ⊆ requested; hosts ⊆ declared) | PASS |
| Organization isolation, RBAC, approval restrictions, audit logging | PASS |
| No secrets in responses/logs | PASS — API returns no keys; audit records config keys not values. Non-secret configuration values are visible to org members (by design, documented) |
| Dependency vulnerabilities (production) | PASS — pip-audit clean; npm audit --omit=dev 0 |

## Verification (task §7)

| Item | Status |
|---|---|
| Backend full suite | PASS — 1330 passed, 1 skipped (GitHub rate limit) |
| Frontend tests (416, of which 50 marketplace), lint, production build | PASS |
| Live end-to-end through the real service layer, real PostgreSQL, real sandbox, signed revocation | PASS |
| mypy: project-configured scope and plugin runtime | PASS (whole-`app` mypy: 718 pre-existing errors, FAIL, not a project gate) |
| pip-audit / npm audit --omit=dev / secret scan | PASS |
| Migrations against real PostgreSQL, drift check | PASS |
| Previously reported failures (attachments, migration drift, seed data, production secret, Dockerfile, Gemini logging, workflow search, frontend attachment UI) | PASS — resolved; see report |
| Docker image build/run | NOT VERIFIED (no container runtime) |
| Windows-native plugin execution | BLOCKED (use WSL2) |
| npm audit of dev tooling | FAIL (accepted, dev-only; `undici`, `source-map-js`) |
| Real-browser end-to-end (Chromium/Firefox) | NOT VERIFIED |

## Known limitations (honest list)

1. **Catalogue entries are descriptions, not packages.** There is no remote registry, publisher accounts, ratings or downloads; installable plugins come only from uploaded signed `.lgpkg` files from publishers in the administrator-configured trust store.
2. **No UI to run a plugin tool** (API exists: `POST /{id}/tools/{tool}/execute`). NOT IMPLEMENTED in the UI. Approving/denying tool calls IS implemented. The server does not forbid an administrator from approving their own tool call (install requests do forbid it).
3. **Runtime is off by default** and needs `LG_PLUGIN_*` configuration; otherwise the UI shows BLOCKED.
4. **Isolation is Linux-only** (namespaces + seccomp, shared kernel; seccomp is a deny-list). No Docker/Podman backend, no AppArmor/SELinux, no cgroup limits on hosts without delegated controllers. Windows requires WSL2 (untested).
5. **Secret configuration values unsupported** (no encrypted secret storage); non-secret config is readable by organization members.
6. **Dependencies between plugins are informational only**; no resolver.
7. Runtime metadata is in a local single-node SQLite store (not PostgreSQL).
8. Sandbox tests can time out under extreme host CPU load (seen once while another suite ran concurrently).
9. Not verified: colour contrast, screen readers, responsive/light-theme visuals, real-browser end-to-end, Docker image build.
10. Dev-tooling npm advisories (`undici`, `source-map-js`) remain unfixed; they are not part of the shipped bundle.
