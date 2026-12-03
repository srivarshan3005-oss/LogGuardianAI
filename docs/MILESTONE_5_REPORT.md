# Milestone 5 implementation report

## Scope actually implemented

- Added additive PostgreSQL models and Alembic migration for conversation summaries, opt-in user memory, and user preferences.
- Added source-attributed extractive conversation summaries. Summaries are created after 16 messages, summarize older messages, retain the last 8 in full, redact common credential patterns, and are passed as explicitly untrusted system context rather than synthetic chat messages.
- Added user-scoped memory CRUD, opt-in retrieval, keyword relevance filtering, secret-pattern rejection, organization scoping, and metadata-only audit events.
- Added persisted settings API for appearance and conversation preference fields, plus memory enablement. Existing profile editing and encrypted BYO AI key endpoints are reused.
- Added Settings UI for memory enablement, adding and deleting saved memories.
- Added summary retrieval API for the conversation UI and tests for provenance and secret filtering.

## Important limitations

- Summarisation is deterministic and extractive, not model-generated. It preserves attributed excerpts and avoids turning assistant suggestions into user-confirmed facts, but it does not yet implement hierarchical multi-level summaries or semantic recovery of arbitrary old sections.
- Memory is explicit/manual only; automatic memory candidate extraction, expiry management UI, and semantic retrieval are not implemented. Users can manually correct and delete entries.
- Milestone 3 tool permission controls are not present as a user preference API in the supplied source. The existing read-only tool registry is not a permission engine; this milestone does not invent a parallel engine. Tool permission management is NOT IMPLEMENTED.
- Message edit version history is NOT IMPLEMENTED because existing edit semantics delete later conversation messages and need a branching/regeneration design to preserve integrity safely.
- Default provider/model controls are not wired to provider execution; existing server governance and BYO key settings remain authoritative. Preference fields are stored but provider-selection integration is not complete.

## Verification

Results are recorded in `docs/ACCEPTANCE_MATRIX.md`. Any unavailable PostgreSQL, Docker, external provider, or frontend dependency check is marked BLOCKED rather than inferred as passing.

## Verification run details (2026-11-27)

- Python syntax compilation: **PASS** — `compileall` completed for backend application, migrations, and tests; a separate AST parse validated 215 Python source files.
- Alembic graph inspection: **PASS** — `alembic heads` reports `m5conversation01 (head)` and `alembic history --verbose` shows the expected parent `m4coding0001`.
- Git whitespace validation: **PASS** — `git diff --check` reported no whitespace errors.
- Focused unit tests: **PASS** — 2 tests passed when the new test module was copied to an isolated `/tmp` test location with `DATABASE_URL` set to SQLite, avoiding the repository-wide `conftest.py` PostgreSQL fixture. This verifies pure provenance and secret-detection helpers only. The same test file under the project test tree remains **BLOCKED** at collection because `psycopg2` is not installed (`ModuleNotFoundError`). Attempted pinned package installation, but package-index DNS/network access was unavailable.
- PostgreSQL migration/API tests: **BLOCKED** — no PostgreSQL driver or test database service is available.
- Frontend checks: **BLOCKED** — `frontend/node_modules` is absent and npm dependency installation is not available in the network-isolated environment.
- `npm audit --offline --audit-level=high`: **PASS** — package-lock audit reported `found 0 vulnerabilities`.
- `pip-audit`: **BLOCKED** — executable is not installed; package index unavailable.
- Docker checks: **BLOCKED** — Docker executable is unavailable (not required for the implemented Milestone 5 functionality).

No end-to-end, database, UI, or full-suite test is represented as passing. The ZIP is a partial implementation and is not an independently verified release candidate.
