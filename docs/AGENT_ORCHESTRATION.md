# Agent orchestration

## Existing specialist system

The existing repository intelligence coordinator is retained. It routes requests to repository, code-analysis, security, performance, incident and infrastructure specialists, each of which reuses an established service rather than duplicating analysis logic.

## M9 hardening

- The planner only emits registered specialist names; duplicate routes are removed.
- A run is bounded to six specialist agents. Async repository/infrastructure calls have a 120-second timeout.
- Agent exceptions are logged server-side and persisted as a generic error class; raw exception messages are not returned in agent task records.
- Shared SQLAlchemy session use is sequential by design. Specialists are not run concurrently against the same session. Parallel execution is not enabled until service/session boundaries are isolated.
- Each specialist result is persisted in `agent_runs` / `agent_task_executions`; the task-centre API scopes these records to the initiating user and organization.
- Agents are analytical only. They do not receive a permission escalation path or direct tool-execution capability.

## Limitations

Agent runs still execute within the request lifecycle and are persisted when complete. They are not yet resumable background jobs. The durable worker described in [BACKGROUND_TASKS.md](BACKGROUND_TASKS.md) currently consumes workflow runs only. No claim is made that agent execution survives an API process crash.
