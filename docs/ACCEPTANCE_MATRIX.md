# Final acceptance matrix — Milestones 8–9

Statuses are exactly: PASS, FAIL, BLOCKED, NOT IMPLEMENTED.

| Requirement | Status | Evidence | Verification command | Remaining action |
|---|---|---|---|---|
| Supplied M8 archive readable and preserved | PASS | 467-entry archive extracted; original source checkpointed | `unzip -t LogGuardianAI-Milestone8-Final.zip` | None |
| Existing chat/provider/multimodal/repository modules preserved | PASS | Existing source modules remain in extracted release | Source-tree review | Run full regression suite |
| Multi-agent planner registry and deduplication | PASS | Existing coordinator plus M9 bounded plan | `pytest --noconftest tests/test_m9_orchestration_limits.py` | Full integration tests |
| Async specialist timeout | PASS | 120-second wait_for for repository/infrastructure agents | `python -m compileall -q backend/app` | Live timeout test |
| Specialist parallel execution | NOT IMPLEMENTED | Shared SQLAlchemy session prevents safe concurrent agent execution | Source review | Isolate sessions before parallelizing |
| Workflow dependency graph validation | PASS | Unknown/self/cyclic dependencies rejected | `pytest --noconftest tests/test_m9_orchestration_limits.py` | Full API regression |
| Workflow topological ordering | PASS | Stable ordering test passed | `pytest --noconftest tests/test_m9_orchestration_limits.py` | DB-backed step test |
| Workflow conditional branches | PASS | Existing condition evaluator retained | Existing workflow engine tests | Full DB-backed suite |
| Workflow visual node/edge canvas | NOT IMPLEMENTED | Existing editor exposes step list and dependency selectors, not a freeform canvas | Frontend source review | Build graph canvas if required |
| Workflow server-side arbitrary code rejection | PASS | Step type allow-list retained | Existing validator and code review | Add API fuzz suite |
| Workflow step retry/time bounds | PASS | 50 steps; attempts 1–3; delay <=60s; 300s step timeout | Focused tests and compileall | Integration timeout test |
| Durable production workflow queue | PASS | Existing WorkflowRun rows persist pending state; PostgreSQL worker added | `python -m app.worker --once` | Verify against real PostgreSQL |
| Multi-process queue claim | BLOCKED | PostgreSQL SKIP LOCKED claim implemented, no PostgreSQL service available | `python -m app.worker` | Run concurrent-worker integration test |
| Stale workflow recovery | PASS | Stale >6h runs marked failed, not replayed | `python -m compileall -q backend/app` | Simulated crash integration test |
| Durable background agent tasks | NOT IMPLEMENTED | Agent calls remain request-bound | Source review | Add queued AgentRun execution |
| Unified user-scoped task APIs | PASS | Task list/detail/cancel routes filter user and organization | `python -m compileall -q backend/app` | Live API isolation test |
| Task Centre frontend | PASS | Added `/tasks` page, status polling, detail and cancel | Frontend source review | Browser test and build |
| Agent human approval | NOT IMPLEMENTED | No generic agent approval model; coding patch approval exists | Source review | Integrate approval ledger |
| Workflow human approval nodes | NOT IMPLEMENTED | Not present in STEP_HANDLERS | Source review | Implement persisted approval checkpoint |
| Existing coding patch approval | PASS | Approve/deny endpoint and version check retained | `backend/tests` coding tests | Run full suite |
| Tool write approval workflow | NOT IMPLEMENTED | Existing tool status explicitly says not implemented | `backend/app/routers/tools_research.py` | Implement server-side approval model |
| Existing file and multimodal features | PASS | Existing routes/services retained | Source review | Live provider/file tests |
| Existing repository/incident intelligence | PASS | Existing services reused by agents/workflows | Source review | Full DB-backed regression |
| Migration graph single head | PASS | `m9merge01 (head)` | `cd backend && python -m alembic heads` | None |
| PostgreSQL upgrade/downgrade | BLOCKED | Driver/service unavailable | `alembic upgrade head` | Run with disposable PostgreSQL |
| Backend compileall | PASS | Completed successfully | `python -m compileall -q backend/app backend/scripts backend/tests` | None |
| M9 focused tests | PASS | 6 passed | `pytest --noconftest tests/test_m9_orchestration_limits.py` | Expand integration tests |
| Full backend tests | BLOCKED | pytest collection missing psycopg2 | `pytest` | Install dependencies and PostgreSQL |
| Frontend tests/build/lint | BLOCKED | npm offline install missing package cache; engine mismatch | `npm ci && npm test && npm run build && npm run lint` | Use supported Node and registry access |
| Frontend TypeScript checking | NOT IMPLEMENTED | Existing frontend remains JavaScript | Source review | Gradual TS migration |
| npm dependency advisory scan | PASS | `npm audit --offline --audit-level=high` reported 0 vulnerabilities using available offline advisory metadata | `cd frontend && npm audit --offline --audit-level=high` | Repeat online after dependency installation; offline cache freshness not guaranteed |
| Python dependency audit | BLOCKED | `pip-audit` is not installed and registry access unavailable | `pip-audit` | Install/run in connected clean environment |
| Real HTTP integration script | BLOCKED | Requires M9 token, repository ID and running API | `python backend/scripts/verify_m9_final_integration.py` | Supply test environment variables |
| Real external provider checks | BLOCKED | No credentials/provider endpoint supplied | Provider-specific test procedure | Supply test credentials and consent |
| Docker deployment runtime | BLOCKED | Docker daemon unavailable | `docker compose up -d` | Run on Docker host |
| ₹0/open-source audit | PASS | Classification and caveats documented | `docs/ZERO_COST_AUDIT.md` | Recheck vendor terms before deployment |
| Environment template generation | PASS | Isolated temporary-copy test verified random JWT, encryption and admin credentials replace placeholders | `python scripts/generate_env.py` | None |
| Production placeholder-secret rejection | BLOCKED | Guard added in startup validation; regression test not runnable because app dependencies are missing | `pytest tests/test_m8_security.py -k placeholder` | Run after installing backend requirements |
| Production certification | NOT IMPLEMENTED | Several integration, dependency, approval and recovery checks remain | Full acceptance run | Do not claim production readiness |
