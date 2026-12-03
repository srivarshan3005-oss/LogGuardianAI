# Milestone 4 implementation report

## Scope delivered in this build

This archive adds an initial, integrated coding-project capability to the Milestone 3 WIP baseline:

- Organization-scoped project records and additive Alembic migration `m4coding0001`.
- ZIP import preserving the original archive under a random server-managed name.
- ZIP path, symlink, file-count, individual-file, total-expanded-size and compression-ratio checks.
- Static indexing for the requested source extensions; Python AST syntax diagnostics with exact parser line numbers; basic import, symbol, manifest and test-path discovery.
- Fixed command identifiers for Python, Node and Java ecosystems. Unknown commands are rejected server-side.
- Docker-only execution; missing CLI/daemon returns `NOT AVAILABLE` and does not run project code on the host.
- A disposable copied workspace, non-root UID, read-only container root, no network, dropped capabilities, no-new-privileges, PID/memory/CPU bounds and bounded response text.
- Persisted project versions, checkpoints, findings, executions, patch proposals and repair records.
- Explicit patch approve/deny endpoint, version guard, safe path checks, Git apply validation in a separate copy, and versioned application.
- Checkpoint rollback creates a new project version and preserves older version workspaces.
- React coding-project page integrated into the existing authenticated application.

## Important incomplete requirements

This is **not a complete acceptance of every requirement in the Milestone 4 master prompt**. The following are not implemented or not verified in this build:

- GitHub-connected project import, encrypted per-user GitHub OAuth token storage, repository/branch/PR/issue/review/CI analysis, and approved GitHub branch/commit/PR writes.
- Model-provider-driven diagnosis and AI unified-diff generation using the existing governance/redaction/provider pipeline.
- Baseline-versus-verification regression comparison and a correct `FIXED` status state machine. Applied patches remain `applied_unverified`.
- Bounded automatic repair mode and iteration/resource budgets.
- Full language-specific compiler/runtime diagnostic parsers beyond Python syntax.
- Import relationships and symbol indexing beyond basic textual imports and Python AST symbols.
- Approval framework reuse: the supplied Milestone 3 WIP contains a read-only assistant tool catalog whose own documentation says write approvals are not implemented. This build uses a one-time explicit patch decision endpoint and audit record; it is not represented as integration with a pre-existing approval framework.
- Live SSE streaming, GitHub write approval, network-enabled dependency installation approval and destination allowlisting.
- OS-enforced disk quotas, a full syscall seccomp profile, robust bounded streaming output capture, and proven descendant termination on timeout. Do not treat the Docker runner as independently security-certified.
- Full live PostgreSQL migration verification, end-to-end browser tests and accessibility audit.

## Verification performed

- Python `compileall` for `backend/app`: PASS.
- Coding primitives smoke check (ZIP extraction + Python syntax finding): PASS.
- `git apply --check` invocation smoke check: PASS.
- Backend pytest collection: BLOCKED because `psycopg2` is not installed in the execution environment; pytest fails while importing the existing backend `conftest.py`.
- Docker CLI/daemon: BLOCKED / NOT AVAILABLE in this environment; no live container security claim is made.
- PostgreSQL and `psql`: BLOCKED / NOT AVAILABLE.
- Frontend dependencies are not installed in this environment; Vitest, lint, build and axe audit are BLOCKED.
- `pip-audit` is not installed; `npm audit` was not run because package dependencies are not installed.

## Security operating rule

Uploaded code is never passed to a host shell. The only project-code execution path is the fixed Docker runner. If Docker cannot be found or its daemon cannot be queried, the runner returns `NOT AVAILABLE`. Never add a host-execution fallback.
