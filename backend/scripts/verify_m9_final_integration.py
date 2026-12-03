#!/usr/bin/env python3
"""Live M9 integration checks against a running local LogGuardianAI server.

Required environment:
  M9_BASE_URL       e.g. http://127.0.0.1:8000
  M9_ACCESS_TOKEN   bearer access token for a normal user
  M9_REPOSITORY_ID  repository connected to the same organization

This uses real HTTP sockets and the server's configured database. It does not
pretend a fake model response is a real-provider check. A live worker must be
running for queued production workflow runs to complete.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.getenv("M9_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
TOKEN = os.getenv("M9_ACCESS_TOKEN", "")
REPOSITORY_ID = os.getenv("M9_REPOSITORY_ID", "")
RESULTS: list[tuple[str, str, str]] = []


def request(method: str, path: str, payload=None, authenticated: bool = True):
    headers = {"Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if authenticated and TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            data = json.loads(raw) if raw else None
        except Exception:
            data = {"detail": "non-JSON error response"}
        return exc.code, data


def record(name: str, status: str, evidence: str):
    RESULTS.append((name, status, evidence))
    print(f"{status:14} {name}: {evidence}")


def main() -> int:
    if not TOKEN or not REPOSITORY_ID:
        record("live configuration", "BLOCKED", "Set M9_ACCESS_TOKEN and M9_REPOSITORY_ID for a test user/repository.")
        return 2

    code, health = request("GET", "/api/health", authenticated=False)
    record("liveness", "PASS" if code == 200 and health.get("status") == "ok" else "FAIL", f"HTTP {code}")

    code, ready = request("GET", "/api/health/ready", authenticated=False)
    record("database readiness", "PASS" if code == 200 and ready.get("status") == "ready" else "FAIL", f"HTTP {code}: {ready}")

    code, identity = request("GET", "/api/auth/me")
    record("authentication", "PASS" if code == 200 and identity.get("id") else "FAIL", f"HTTP {code}")
    if code != 200:
        return 1

    code, tasks = request("GET", "/api/tasks?limit=10")
    record("task ownership API", "PASS" if code == 200 and isinstance(tasks.get("items"), list) else "FAIL", f"HTTP {code}")

    code, agent = request("POST", f"/api/repositories/{REPOSITORY_ID}/agents/ask", {
        "message": "Review code quality and risky modules in this repository.",
        "force_agents": ["code_analysis"],
    })
    agent_ok = code == 200 and agent.get("status") in {"completed", "partial"} and bool(agent.get("id"))
    record("multi-agent execution", "PASS" if agent_ok else "FAIL", f"HTTP {code}; run_id={agent.get('id') if isinstance(agent, dict) else None}")

    workflow_payload = {
        "repository_id": REPOSITORY_ID,
        "name": f"M9 live verification {int(time.time())}",
        "description": "Temporary non-destructive production integration verification.",
        "trigger_type": "manual",
        "is_active": True,
        "steps": [
            {"id": "health", "type": "repository_health", "name": "Repository health", "config": {}, "depends_on": []},
            {"id": "notify", "type": "notification", "name": "Record verification", "config": {"message": "M9 live verification workflow completed", "severity": "info"}, "depends_on": ["health"]},
        ],
    }
    code, workflow = request("POST", "/api/workflows", workflow_payload)
    if code not in (200, 201) or not workflow.get("id"):
        record("workflow create/validation", "FAIL", f"HTTP {code}: {workflow}")
        return 1
    record("workflow create/validation", "PASS", f"workflow_id={workflow['id']}")

    code, validation = request("POST", f"/api/workflows/{workflow['id']}/validate")
    record("workflow server validation", "PASS" if code == 200 and validation.get("valid") else "FAIL", f"HTTP {code}: {validation}")

    code, run = request("POST", f"/api/workflows/{workflow['id']}/run", {"trigger_context": {"source": "m9-live-verification"}})
    if code not in (200, 201) or not run.get("id"):
        record("workflow queue", "FAIL", f"HTTP {code}: {run}")
        return 1
    run_id = run["id"]
    record("workflow queue", "PASS", f"durable run_id={run_id}; initial status={run.get('status')}")

    terminal = None
    for _ in range(90):
        code, terminal = request("GET", f"/api/workflows/{workflow['id']}/runs/{run_id}")
        if code != 200:
            break
        if terminal.get("status") in {"completed", "failed", "cancelled"}:
            break
        time.sleep(2)
    complete = code == 200 and terminal and terminal.get("status") == "completed"
    record("workflow execution and persisted result", "PASS" if complete else "BLOCKED" if code == 200 and terminal and terminal.get("status") in {"pending", "running"} else "FAIL", f"HTTP {code}; final={terminal.get('status') if terminal else None}")

    code, task = request("GET", f"/api/tasks/{run_id}")
    record("task detail retrieval", "PASS" if code == 200 and task.get("id") == run_id else "FAIL", f"HTTP {code}")

    if complete:
        steps = task.get("steps", [])
        dependencies_ok = len(steps) == 2 and all(step.get("status") == "completed" for step in steps)
        record("dependency-ordered workflow steps", "PASS" if dependencies_ok else "FAIL", f"steps={[(s.get('step_id'), s.get('status')) for s in steps]}")

    blocked = [name for name, status, _ in RESULTS if status == "BLOCKED"]
    failed = [name for name, status, _ in RESULTS if status == "FAIL"]
    print(f"\nSummary: {len(RESULTS)-len(blocked)-len(failed)} PASS, {len(failed)} FAIL, {len(blocked)} BLOCKED")
    return 1 if failed else 2 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
