# Step 3 Test Report — Plugin Marketplace and Management UI

Status vocabulary: **PASS** (executed and succeeded) · **FAIL** · **BLOCKED** (environment prevents it) · **NOT IMPLEMENTED** · **NOT VERIFIED** (not executed).

Environment of the runs below: Ubuntu 24.04 container, Python 3.12, Node (npm ci from the lockfile), **real PostgreSQL 16.15** (`logguardian_test`),
real Linux namespace + seccomp sandbox as root. No mocked database. Results are from the working tree that became this archive. The delivery message records the same suites re-run from a fresh extraction of the final ZIP (an archive cannot contain its own hash or its own post-build results).

## Starting point (uploaded checkpoint, before any change)

| Suite | Result |
|---|---|
| Backend, full | 19 failed, 1306 passed, 1 skipped |
| Frontend vitest | 4 failed, 361 passed |
| Frontend lint / build | 0 errors / OK |
| `alembic check` | drift: 3 items (not plugin tables) |
| `pip-audit` / `npm audit --omit=dev` | PyJWT advisories / axios + follow-redirects (high) |

## Final results

| Check | Command | Result |
|---|---|---|
| Backend, full suite | `cd backend && python -m pytest` | **PASS** — 1330 passed, 1 skipped, 0 failed (1331 collected) |
| Marketplace API (RBAC, org isolation, no self-approval, lifecycle, audit, fail-closed) | `pytest tests/test_plugin_marketplace_api.py` | **PASS** — 53 tests |
| Backend ↔ UI response contract | `pytest tests/test_marketplace_ui_contract.py` | **PASS** — 3 tests (every field the UI reads; tool-approval decisions) |
| Plugin archive/integrity, signing, manifest v2, trust, revocation | `tests/test_plugin_archive_integrity.py`, `test_plugin_signing_package.py`, `test_plugin_manifest_v2.py`, `test_plugin_revocation_trust_cli.py`, `test_m11_plugin_manifest.py` | **PASS** — 40 + 51 + 54 + 43 + 10 tests |
| Runtime core, service, router glue, real sandbox | `tests/test_runtime_core.py`, `test_runtime_service.py`, `test_runtime_router_glue.py`, `test_runtime_sandbox.py` | **PASS** — 32 + 47 + 12 + 57 tests |
| Isolation verification script | `python backend/scripts/verify_plugin_runtime.py` | **PASS** — overall PASS in root and unprivileged-userns modes |
| Migrations on real PostgreSQL | `alembic upgrade head`, `alembic check`, `downgrade -1`, `upgrade head`; `tests/test_migration_drift.py`, `tests/test_chat_migration.py` | **PASS** — single head `m12drift01`; "No new upgrade operations detected" |
| Frontend lint | `cd frontend && npm run lint` | **PASS** — 0 warnings, 0 errors |
| Frontend tests, full | `npx vitest run` | **PASS** — 42 files, 416 tests, 0 failed, 0 skipped |
| Marketplace frontend tests | `src/pages/marketplace/__tests__/marketplace.test.jsx` (36), `marketplace.a11y.test.jsx` (11), `src/components/marketplace/__tests__/ConfigForm.test.jsx` (3) | **PASS** — 3 files, **50 tests** |
| Frontend production build | `npm run build` | **PASS** |
| **Live end-to-end** (real backend + PostgreSQL + real sandbox, driven through the real frontend service layer) | `PGPASSWORD=… ./scripts/live_marketplace_check.sh` (`npm run test:live`) | **PASS** — 6 lifecycle tests + 1 revocation test, 0 server tracebacks/5xx |
| mypy (project-configured scope) | `cd backend && python -m mypy` | **PASS** — no issues in 16 source files (was 4 errors) |
| mypy (plugin runtime and router) | `python -m mypy app/plugins app/routers/plugin_runtime.py` | **PASS** — no issues in 27 source files (was 15 errors) |
| mypy (whole `app/`, not a project gate) | `python -m mypy app` | **FAIL (pre-existing, not addressed)** — 718 errors in 68 files, identical on the untouched checkpoint; almost all SQLAlchemy `Column[...]` typing in unrelated services |
| Python dependency audit | `pip-audit -r backend/requirements.txt` | **PASS** — no known vulnerabilities (PyJWT 2.13.0 → 2.15.0) |
| npm production audit | `npm audit --omit=dev` | **PASS** — 0 vulnerabilities (axios 1.18.1 → 1.21.1) |
| npm audit incl. dev tooling | `npm audit` | **FAIL (accepted, dev-only)** — advisories in `undici` and `source-map-js` pulled in by test/build tooling; not in the production bundle; not fixed |
| Secret scan | `grep` for private-key bodies, Anthropic/Google/GitHub/AWS key patterns, `.env`, `*.pem`, databases | **PASS** — only documented fake fixtures (`sk-ant-api03-thisexactstringmustneverrender`, AWS's published `AKIAIOSFODNN7EXAMPLE`, `MIIEsecretsecretsecret`) inside redaction tests; no `.env`, key or database files |

The one backend skip is `tests/test_repositories.py:119` (GitHub API rate limit in this environment; set `GITHUB_TOKEN`), unrelated to the marketplace.

### What the live end-to-end run covers
Real application (`uvicorn`), real PostgreSQL 16, packages built/signed/verified with the documented `python -m app.plugins.cli`, real Linux-namespace sandbox, and the frontend's own `marketplaceService` + axios (real multipart upload):
member overview and metadata-only catalogue; inspection of a signed **metadata-only** package (verified but not installable), an **unsigned** package (not eligible) and an executable package (six checks pass); a member's direct install refused (403); one-pending-request-per-plugin rule; non-admin approve/deny refused; denial; an administrator's own request cannot be self-approved (403); a **second administrator** approves; plugin starts disabled; config validation (422); member cannot enable; admin enables through the real isolation gate; a tool needing approval returns `approval_required` and does not run; admin approves that exact call; the plugin **really runs in the sandbox** and returns its output; the approval is single-use (re-use refused); execution log and audit entries; update to 1.1.0 (disabled afterwards; downgrade refused 409); version history; rollback (disabled afterwards); audit hash chain intact; then a **signed revocation** of the publisher key: the installed plugin is flagged revoked and cannot be enabled, new packages from that key are blocked, and the admin uninstalls it.

## Regressions investigated and resolved

Every failure listed in the task was reproduced first. Almost all were **stale tests asserting behaviour that had since been deliberately hardened**; in each case the
test was updated to assert the current, stricter behaviour, and the product security check was left untouched. No test was deleted.

| Area | Root cause | Resolution |
|---|---|---|
| `main.py` `app` rebinding; `runner.py` `text()` shadowing | Historical fixes | Verified correct: `from app import models_plugin as _models_plugin`; `sql_text` in `run_turn`; regression tests pass |
| Production secret validation | Test secret was 31 chars; policy requires ≥ 32 | Test fixture lengthened; policy unchanged |
| Dockerfile | CMD lacked `exec` | `CMD ["sh","-c","exec uvicorn …"]`; Docker image build itself **NOT VERIFIED** (no container runtime here), static deployment tests PASS |
| Gemini key logging | Key already moved from URL to `x-goog-api-key` header | Test now asserts key is in the header and never in the URL |
| Workflow source search | Engine redacts all exception text | New `StepConfigError` surfaces only author-controlled config messages; other errors stay redacted |
| Migration drift | Chat test used `downgrade -1` (now hits plugin migration); `alembic check` found 3 unrelated differences | Test uses explicit revisions; migration `m12drift01` fixes the 3 differences; permanent drift test added |
| Attachments | Image pixels now need server opt-in **and** org consent **and** a verified vision model; worker uses `Popen`; legacy `.doc` needs a valid OLE header; OCR is a real optional feature | Tests updated; added fail-closed test "no pixels by default" |
| API integration seed data | Incidents no longer built at startup | Tests build incidents through the real admin rebuild endpoint |
| Frontend attachment UI | `.doc` is now accepted; dialog wording improved | Tests updated; positive `.doc` test added |
| Sandbox test seen once failing | Occurred only while the frontend suite ran concurrently (load) | Passes alone and in the clean full run; **flakiness under heavy CPU load remains possible** |

## Reconciliation of earlier test statements

An earlier hand-over message said "Frontend marketplace tests: NOT IMPLEMENTED". That was true when it was written (the checkpoint had no marketplace frontend at all) and has been superseded; it was not edited into a contradictory state afterwards. Counts at each point, all measured:

| Point in time | Marketplace frontend tests |
|---|---|
| Uploaded checkpoint | 0 (no marketplace frontend existed) |
| First complete UI | 29 (26 behaviour + 3 config form) |
| After axe + keyboard tests | 41 (27 + 11 + 3) |
| **Final** | **50 in 3 files** (36 behaviour + 11 axe + 3 config form); whole frontend 416 |

The 36 behaviour tests cover: browse (metadata-only cards with no install control, server-side search/filter, empty and error-with-retry states, BLOCKED when runtime is 503, execution-BLOCKED when isolation is unverified), role-gated navigation, the install flow (member request, admin install, host requirement, server refusal, failed-verification and metadata-only packages offer no action), requests (reduced-permission approval, no self-approval button, server refusal, member view, empty state), installed management (blocked reasons, enable success and refusal, uninstall/rollback confirmation, disabled rollback, read-only member view, versions/logs/audit tabs, ARIA tab keyboard behaviour, 404), updates (inspect → confirm → host selection, refusal, cannot-update, status messages, member exclusion) and tool-call approvals (confirm-then-approve, deny failure, decided/empty states). The live test file (`marketplaceService.live.test.js`, 7 tests) is separate and opt-in (`npm run test:live`), excluded from the default 416.

## What the tests do and do not prove

* Frontend behaviour tests mock the service layer. Their correspondence to the real API is established by the **contract test**, which fails if the backend renames or drops any field the UI reads, and by the API tests.
* Accessibility: axe-core runs on every marketplace view (markup-level: names, roles, labels, ARIA, tables). **Colour contrast is NOT VERIFIED** (jsdom cannot compute it). Screen-reader and real-browser keyboard behaviour is **NOT VERIFIED** beyond unit tests (tab arrow-key navigation and dialog focus are covered by ordinary tests/the shared dialog).
* A live run of the **service layer** against a real backend is verified (above). **No real-browser run** (rendered pages in Chromium/Firefox clicking through the UI) was performed: **NOT VERIFIED** (no browser can be installed in this environment). Responsive layout and light/dark appearance were not visually inspected: **NOT VERIFIED**.
* Windows-native execution: **BLOCKED** (Linux namespaces required; WSL2 untested).
