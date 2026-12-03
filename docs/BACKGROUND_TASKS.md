# Background tasks and recovery

## Durable workflow execution

`workflow_runs` is the durable queue record. The API commits a `pending` run before returning. In non-production development/test mode, the existing in-process scheduler continues to execute runs to preserve the established local developer workflow. In production, the API leaves the row pending; the separately supervised process `python -m app.worker` polls and claims it.

On PostgreSQL, workers claim with `SELECT ... FOR UPDATE SKIP LOCKED`, then commit the transition to `running` before execution. Multiple worker processes therefore do not claim the same pending row. SQLite is supported only for a single local worker; production worker startup refuses non-PostgreSQL databases.

## Recovery semantics

A worker marks runs that remain `running` for more than six hours as `failed` with an explicit lease-expired message. It does not replay them automatically: a workflow step may have produced an external side effect before the crash, and automatic replay could duplicate that effect. An operator/user should inspect the run and explicitly start a new run. Cancellation is persisted and checked between steps; an in-flight step may finish before cancellation is observed.

## Production startup

The Docker Compose production file starts a separate `worker` service alongside the API. Keep one scheduler-enabled deployment only if a distributed scheduler lease is implemented; current production defaults keep in-process scheduler loops disabled. The worker currently processes workflow runs; agent runs remain request-bound.

## Operations

- Check API readiness at `/api/health/ready`.
- Inspect user-owned execution records at `/api/tasks`.
- Inspect one task at `/api/tasks/{id}`.
- Request cancellation for an eligible workflow run with `POST /api/tasks/{id}/cancel`.
- Check worker logs for claimed run IDs and failure summaries. Do not log task prompts or provider secrets.
