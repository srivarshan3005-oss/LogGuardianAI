# LogGuardianAI Step 4 — Agent Tool Gateway

## Security boundary

Built-in specialists remain analytical. No LLM chat function-calling is enabled in this step. An agent can invoke a plugin tool only when all of these are true:

1. An organization administrator explicitly registers the tool from an installed plugin.
2. The agent presents a server-issued principal credential in `X-Agent-Principal`. The server resolves its hash and organization; request JSON cannot select an identity.
3. The registration is enabled and the installed plugin is currently enabled.
4. The installed package is freshly verified by the existing runtime service. The runtime independently rechecks signature, package integrity, manifest/tool definitions, revocation, grants and sandbox availability before execution.
5. The agent first submits an action request. The gateway stores canonical JSON only while pending (maximum 8 KB), displays the exact input to administrators and binds approval to its SHA-256.
6. A human organization administrator other than the principal owner approves or rejects. The input is purged immediately after a decision. Expiry also purges it.
7. The agent reruns with the same approval ID and exact canonical input. A conditional database update consumes the approval once. A mismatch, replay, expiry, suspended registration, audit failure or runtime isolation failure blocks execution.

The gateway writes a durable authorization audit record before calling the runtime. Runtime-level tool approvals, where declared by a plugin, remain an additional human approval layer. This is deliberately fail-closed.

## API

All administrative routes require a signed-in organization administrator:

- `POST /api/v1/agent-tools/principals` — issue a principal; raw token is returned once.
- `GET /api/v1/agent-tools/principals` — list this organization's principal metadata (never credentials).
- `POST /api/v1/agent-tools/principals/{id}/suspend` — revoke a principal.
- `GET /api/v1/agent-tools/registrations` — list this organization's registrations.
- `POST /api/v1/agent-tools/registrations` — register `{ "plugin_id": "...", "tool_name": "..." }`.
- `POST /api/v1/agent-tools/registrations/{id}/suspend` — suspend.
- `POST /api/v1/agent-tools/registrations/{id}/enable` — re-enable.
- `GET /api/v1/agent-tools/approvals?status=pending` — inspect exact pending inputs.
- `POST /api/v1/agent-tools/approvals/{id}/decision` — `{ "decision": "approved" | "denied" }`.

Agent invocation requires `X-Agent-Principal`:

- `GET /api/v1/agent-tools/discovery` with `X-Agent-Principal` lists only registered, enabled and freshly verified tools.
- `POST /api/v1/agent-tools/invoke/{plugin_id}/{tool_name}` with `{ "input": { ... } }` creates or deduplicates a pending approval.
- Rerun the same endpoint with `{ "input": { ... }, "approval_id": "..." }` after approval.

The gateway never accepts `principal_id`, organization ID, role, or an acting user from the agent request body. A per-principal budget caps new approval requests at 20 per minute; API rate limits are also applied. Plugin descriptions and tool outputs are untrusted data: consumers must not treat them as system instructions, and the gateway does not interpolate them into agent policy prompts.

## Python SDK

The small synchronous client is `app.plugins.agent_sdk.AgentToolClient` and uses the existing free `httpx` dependency. Example:

```python
import os
from app.plugins.agent_sdk import AgentToolClient

with AgentToolClient(
    os.environ["LOGGUARDIAN_URL"],
    os.environ["LOGGUARDIAN_AGENT_PRINCIPAL"],
) as gateway:
    available_tools = gateway.discover()
    approval = gateway.invoke(
        "example-plugin",
        "summarize_incident",
        {"incident_id": "INC-123"},
    )
    if approval["status"] == "approval_required":
        print("Waiting for administrator approval:", approval["approval_id"])
        # After a human approves in LogGuardianAI, rerun the exact same input:
        # result = gateway.invoke("example-plugin", "summarize_incident",
        #                         {"incident_id": "INC-123"},
        #                         approval_id=approval["approval_id"])
```

Use HTTPS outside loopback development. Inject the principal through a secret manager/environment variable; never place it in prompts, source control, plugin manifests, or logs. Do not automatically poll or approve actions.

## Developer CLI

From `backend`:

```powershell
python -m app.plugins.cli lint-v2 .\examples\agent-tool-plugin\manifest.json
python -m app.plugins.cli validate .\examples\agent-tool-plugin\manifest.json
```

`lint-v2` uses the existing strict v2 manifest validator. `agent-test` validates a sample JSON input against the manifest schema without executing plugin code. Signing and trust operations remain in the existing `lgplugin` workflow; this step does not weaken signature requirements.

## Migrations and operations

Apply migrations with `alembic upgrade head`. For a local development database the existing development startup `create_all` registers the new metadata tables, but production must use Alembic. Use the Agent Tools page at `/agent-tools` as an organization administrator.

## Explicit exclusions

- Chat LLM function-calling is deferred to Step 5.
- No direct host data broker or sandbox-to-database path is introduced for `logs:read`.
- No agent can approve, reject, or grant itself permissions.
- The `agent_tool` workflow step and `multi_agent.invoke_registered_agent_tool` adapter route only through this gateway. A workflow step without an approved action fails with a generated approval ID; after a human decision, rerun the workflow with `approval_id` in that step's config. No `awaiting_approval` state is created or persisted.
- No workflow state is changed while approval is pending; workflow integration uses fail-and-rerun.
- The existing runtime isolation gate remains authoritative. If the gate is unavailable, execution is blocked.
