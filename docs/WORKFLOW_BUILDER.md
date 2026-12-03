# Workflow builder

The repository workflow editor supports server-defined step types, manual and existing event/metric trigger definitions, conditional branches, retry policy, and dependencies between steps.

## Dependency format

Each step may include `depends_on: ["step-id"]`. The server validates references, self-dependencies and cycles, then applies a stable topological ordering. A step is skipped if any dependency did not complete successfully. Conditions are evaluated against the persisted execution context. Output references use the existing `${steps.<id>.output.<path>}` syntax.

The editor exposes dependency selection and the API remains authoritative: client-supplied code is never evaluated. The server allow-lists step types and bounds workflows to 50 steps, retries to 1–3 attempts, retry delay to 0–60 seconds, and each step execution to 300 seconds.

## Current limitations

- The current execution engine is sequential, even when two nodes have no dependency edge. Dependency ordering is implemented; parallel DAG execution is not.
- Arbitrary code steps are not accepted.
- Production manual workflow runs are queued for the separate worker. Scheduled/event trigger dispatch is not enabled in the production Compose profile because there is not yet a distributed scheduler leader/lease.
- Human approval nodes are not implemented in the workflow engine. Coding patch proposals have a separate approve/deny endpoint.
