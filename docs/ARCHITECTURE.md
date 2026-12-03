
## Milestone 9 integration

The existing repository specialist coordinator and workflow engine remain the authoritative implementations. A task API presents existing `AgentRun` and `WorkflowRun` records without shadowing them. Production workflow execution is separated into `app.worker`, which claims committed pending workflow runs from PostgreSQL using `FOR UPDATE SKIP LOCKED`. Agent execution remains synchronous and sequential because current specialists share a SQLAlchemy session. See `AGENT_ORCHESTRATION.md` and `BACKGROUND_TASKS.md`.
