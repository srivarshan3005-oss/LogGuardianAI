# Milestone 8 implementation report

- Local branch: `milestone-8-hardening`
- Milestone 7 source checkpoint: `1253d5d`
- Milestone 8 implementation commit: `a98cff2` (final report/acceptance verification: `60315cc`)

## Implemented in source

- Replaced python-jose imports/dependency with PyJWT and explicit HS256, issuer, audience, expiry, subject, token-type, and role claim validation.
- Refresh now checks that the account still exists and uses the current database role and organization.
- Removed the Gemini one-shot API key from URL query strings; credentials are sent in `x-goog-api-key`.
- Production startup rejects weak/default secrets and missing Redis configuration; production no longer runs `create_all`, demo seeds, implicit admin creation, or incident rebuilds.
- Added explicit production admin bootstrap script.
- Added identity-aware rate-limit keys and Redis storage configuration.
- Added PostgreSQL advisory-lock coordination for chat generation; SQLite/development remains process-local. Production Compose disables in-process workflow and infrastructure scheduler loops until a separately coordinated worker is deployed.
- Matched SQLAlchemy uniqueness constraint and unique-index names to existing migration names for `code_embeddings.file_id` and `user_ai_settings.user_id`.
- Added database advisory-lock serialization for explicit incident rebuild operations and sanitized inbound request correlation IDs.
- Made the Compose backend readiness check use `/api/health/ready`; kept the image-level liveness check database-independent.
- Added security tests, mypy and pip-audit configuration, deployment/security/backup documentation, and this report.

## Verification status

- `python -m compileall -q backend/app backend/scripts backend/tests scripts`: PASS.
- Final ZIP integrity test and fresh extraction: PASS (467 files; no excluded artifacts).
- Fresh-extracted copy `compileall` and Compose YAML parse: PASS.
- SQLAlchemy metadata inspection using an in-memory SQLite engine: PASS for the two expected unique constraint and unique index names.
- Docker Compose YAML parse with PyYAML: PASS.
- `git diff --check`: PASS.
- Backend pytest: BLOCKED before test collection because `psycopg2` is not installed in the execution environment.
- Missing runtime packages detected in the environment: `passlib`, `slowapi`, `psycopg2`, and `redis`.
- Live verification harness: BLOCKED at dependency import because application runtime dependencies (including SlowAPI) are not installed.
- Frontend tests/build/lint: BLOCKED because `node_modules` is absent (`oxlint`, `vite`, and `vitest` commands not found); npm registry DNS resolution failed.
- `npm audit`: BLOCKED because `registry.npmjs.org` could not be resolved.
- `pip-audit` is not installed; fresh dependency resolution and mypy are BLOCKED by unavailable packages/registry access. Docker CLI/daemon, Redis, PostgreSQL migration and restore checks are BLOCKED because the required tools/services are unavailable.

This execution environment has no DNS/network access to package registries and no PostgreSQL/Redis service. Consequently package re-resolution, npm audit, pip-audit, live multi-worker integration, Alembic upgrade/downgrade against populated PostgreSQL, full backend tests, and Docker deployment validation are BLOCKED. No result is marked PASS unless executed. The ZIP is an implementation handoff, not a production-readiness certification. Run `backend/scripts/verify_m8_production_hardening.py` in an environment with the required dependencies and services.

## Dependency audit notes

- Python requirements replace `python-jose[cryptography]` with `PyJWT==2.13.0`; `ecdsa` is not listed as a direct dependency. Fresh dependency resolution and `pip-audit` remain BLOCKED.
- Frontend lockfile currently pins Axios `1.18.1` and follow-redirects `1.16.0`. `npm audit` could not reach the registry, so their current advisory status and any fixed-version requirement remain BLOCKED; no speculative package bump was applied.

## Known limitations

- No persistent refresh-token family/revocation store was added; access tokens remain valid until expiry after password changes.
- Organization-aware throttling partitions per organization and user but does not yet enforce a separate aggregate organization ceiling.
- Distributed conversation locks are PostgreSQL-specific; SQLite is intentionally local-only. Conversation request-side writes can still occur before the streaming runner acquires its lock; this requires further transaction-boundary work and is not claimed fully resolved. A distributed background-job worker/leader-election mechanism is not implemented; production Compose keeps in-process schedulers disabled.
- Frontend TypeScript migration and DiffDashboard warning cleanup require running the frontend toolchain and are not claimed complete.
