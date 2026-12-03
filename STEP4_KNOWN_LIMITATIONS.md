> **Update:** limitation 1 is superseded for PostgreSQL tests, migration and frontend build — see `ULTIMATE_STATUS_REPORT.md` for the verified results of this pass. Sandbox execution and Windows installation remain unverified.

# LogGuardianAI Step 4 — Known Limitations and Security Risks

1. **Release verification remains incomplete.** The PostgreSQL-backed test suite and migration could not run because the environment lacks `psycopg2` and package-network access. The frontend dependencies could not be installed because the npm cache is incomplete. Treat this archive as an implementation candidate, not a production-certified release.
2. **Sandbox execution is host-dependent.** Agent tool execution delegates to the existing Step 3 plugin runtime. If its signature/revocation checks or verified isolation gate fail, execution is blocked. A real sandbox run has not been verified in this environment.
3. **Plugin-declared approvals remain an additional layer.** If a signed manifest marks a tool `requires_approval`, the runtime's existing human approval remains in force after the Agent Tool Gateway approval. The gateway supports the follow-up runtime approval ID; both approvals are required.
4. **Workflow approval uses fail-and-rerun.** The `agent_tool` workflow step fails the current run with the approval ID. After the exact input is approved, the operator reruns the workflow with `approval_id` (and, if applicable, `runtime_approval_id`) in the step config. No `awaiting_approval` workflow state is introduced.
5. **Chat LLM function-calling is deferred to Step 5** as approved in D1. Built-in specialists remain analytical; opt-in registered plugin tools are only invoked through the gateway adapter.
6. **No direct host data broker or sandbox-to-database access** is introduced for `logs:read`.
7. **Distributed rate limiting** depends on the existing shared Redis configuration. The gateway additionally enforces a per-principal approval-request budget; verify shared Redis before multi-worker production deployment.
8. **Frontend verification is outstanding.** The Agent Tools page has been added and routed behind administrator access, but browser-based accessibility and production-build checks must be completed on a machine with installed frontend dependencies.
9. **Migration deployment is outstanding.** Apply `alembic upgrade head` against a backed-up staging database before production. The new revision is `s4agentgw01`.
