# Workflow Template Guide

Existing LogGuardianAI workflow engine remains the primary workflow implementation. Milestone 11 does not register new executable plugin workflow templates. A `local-log-analysis` catalogue record is descriptive only. Build executable templates with the existing workflow engine and its validation/permission model until plugin workflow contracts are implemented and reviewed.


## Step 4: agent_tool (opt-in, human-approved)

The `agent_tool` step accepts a plugin ID, tool name, object input, and optionally an approval ID. It does not make the workflow wait in a new approval state. The first run creates a pending approval and fails the workflow with the approval ID. An organization administrator reviews the exact canonical input in Agent Tools, approves it, and an operator reruns the workflow with the approval ID in the step configuration.

```json
{
  "type": "agent_tool",
  "config": {
    "plugin_id": "example-plugin",
    "tool_name": "summarize_incident",
    "input": {"incident_id": "INC-123"},
    "approval_id": null
  }
}
```

If the signed plugin tool also declares `requires_approval`, its existing runtime approval is an additional layer; use `runtime_approval_id` on the subsequent rerun. The plugin runtime continues to verify the signed package and isolation boundary.
