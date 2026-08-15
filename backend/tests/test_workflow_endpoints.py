"""Endpoint-level tests for the Workflow Automation Engine
(app/routers/workflows.py). Complements tests/test_workflow_engine.py
(which drives execute_run() directly and deterministically); these tests
exercise the actual HTTP surface, polling for async run completion the way
a real client would."""
import time

import pytest

from tests.test_repository_intelligence_endpoints import _mock_github_with_files

_FILES = {
    "app/main.py": "import app.service\n\ndef main():\n    return app.service.run()\n",
    "app/service.py": "# Runs the core workflow\ndef run():\n    return validate_password('x')\n\n"
                      "def validate_password(pw):\n    api_key = 'sk-hardcoded12345'\n    return len(pw) > 8\n",
}


@pytest.fixture()
def wf_repo(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"wf-api-repo-{username}"})
    repo_id = resp.json()["id"]
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.json()["last_sync_status"] == "ok"
    return repo_id, headers


def _wait_for_terminal_run(client, headers, workflow_id, run_id, timeout=8):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        resp = client.get(f"/api/workflows/{workflow_id}/runs/{run_id}", headers=headers)
        assert resp.status_code == 200
        last = resp.json()
        if last["status"] in ("completed", "failed", "cancelled"):
            return last
        time.sleep(0.1)
    raise AssertionError(f"Run {run_id} did not reach a terminal state within {timeout}s: {last}")


def _simple_workflow_payload(repo_id, **overrides):
    payload = {
        "repository_id": repo_id,
        "name": "CI health check",
        "description": "Runs a health check and notifies.",
        "steps": [
            {"id": "health", "type": "repository_health", "config": {}},
            {"id": "notify", "type": "notification", "config": {"message": "done"}},
        ],
        "trigger_type": "manual",
    }
    payload.update(overrides)
    return payload


# --- CRUD -----------------------------------------------------------------------

def test_create_workflow(client, wf_repo):
    repo_id, headers = wf_repo
    resp = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id))
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "CI health check"
    assert body["is_active"] is True
    assert len(body["steps"]) == 2


def test_create_workflow_rejects_invalid_step_type(client, wf_repo):
    repo_id, headers = wf_repo
    payload = _simple_workflow_payload(repo_id, steps=[{"id": "s1", "type": "not_a_real_type", "config": {}}])
    resp = client.post("/api/workflows", headers=headers, json=payload)
    assert resp.status_code == 422


def test_create_workflow_rejects_missing_repository(client, wf_repo):
    _, headers = wf_repo
    payload = _simple_workflow_payload("repo_does_not_exist")
    resp = client.post("/api/workflows", headers=headers, json=payload)
    assert resp.status_code == 404


def test_list_workflows_scoped_to_repository(client, wf_repo):
    repo_id, headers = wf_repo
    client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id))
    resp = client.get("/api/workflows", headers=headers, params={"repository_id": repo_id})
    assert resp.status_code == 200
    assert len(resp.json()) >= 1
    assert all(w["repository_id"] == repo_id for w in resp.json())


def test_get_update_delete_workflow(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    wf_id = created["id"]

    got = client.get(f"/api/workflows/{wf_id}", headers=headers)
    assert got.status_code == 200
    assert got.json()["id"] == wf_id

    updated = client.put(f"/api/workflows/{wf_id}", headers=headers, json={"name": "Renamed", "is_active": False})
    assert updated.status_code == 200
    assert updated.json()["name"] == "Renamed"
    assert updated.json()["is_active"] is False

    deleted = client.delete(f"/api/workflows/{wf_id}", headers=headers)
    assert deleted.status_code == 204
    assert client.get(f"/api/workflows/{wf_id}", headers=headers).status_code == 404


def test_update_workflow_rejects_invalid_definition(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    resp = client.put(f"/api/workflows/{created['id']}", headers=headers,
                       json={"steps": [{"id": "s1", "type": "nope"}]})
    assert resp.status_code == 422


def test_duplicate_workflow_creates_inactive_copy(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    dup = client.post(f"/api/workflows/{created['id']}/duplicate", headers=headers)
    assert dup.status_code == 201
    body = dup.json()
    assert body["id"] != created["id"]
    assert body["is_active"] is False
    assert "(copy)" in body["name"]
    assert body["steps"] == created["steps"]


def test_enable_disable_workflow(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    wf_id = created["id"]
    off = client.post(f"/api/workflows/{wf_id}/disable", headers=headers)
    assert off.json()["is_active"] is False
    on = client.post(f"/api/workflows/{wf_id}/enable", headers=headers)
    assert on.json()["is_active"] is True


def test_validate_workflow_endpoint(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    resp = client.post(f"/api/workflows/{created['id']}/validate", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["valid"] is True
    assert resp.json()["errors"] == []


def test_step_types_catalog(client, wf_repo):
    _, headers = wf_repo
    resp = client.get("/api/workflows/step-types", headers=headers)
    assert resp.status_code == 200
    assert "repository_health" in resp.json()["step_types"]
    assert "multi_agent" in resp.json()["step_types"]
    assert "scheduled" in resp.json()["trigger_types"]


# --- Execution --------------------------------------------------------------------

def test_run_workflow_manually_and_poll_to_completion(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    run_resp = client.post(f"/api/workflows/{created['id']}/run", headers=headers)
    assert run_resp.status_code == 201
    run = run_resp.json()
    assert run["trigger_type"] == "manual"
    assert run["status"] in ("pending", "running", "completed")

    finished = _wait_for_terminal_run(client, headers, created["id"], run["id"])
    assert finished["status"] == "completed"
    assert len(finished["steps"]) == 2
    assert all(s["status"] == "completed" for s in finished["steps"])
    assert finished["steps"][0]["step_id"] == "health"
    assert "score" in finished["steps"][0]["output"] and "grade" in finished["steps"][0]["output"]


def test_run_disabled_workflow_is_rejected(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    client.post(f"/api/workflows/{created['id']}/disable", headers=headers)
    resp = client.post(f"/api/workflows/{created['id']}/run", headers=headers)
    assert resp.status_code == 409


def test_run_history_and_step_history(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    run = client.post(f"/api/workflows/{created['id']}/run", headers=headers).json()
    _wait_for_terminal_run(client, headers, created["id"], run["id"])

    history = client.get(f"/api/workflows/{created['id']}/runs", headers=headers)
    assert history.status_code == 200
    assert any(r["id"] == run["id"] for r in history.json())

    detail = client.get(f"/api/workflows/{created['id']}/runs/{run['id']}", headers=headers)
    assert detail.status_code == 200
    assert len(detail.json()["steps"]) == 2


def test_cancel_already_terminal_run_is_rejected(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    run = client.post(f"/api/workflows/{created['id']}/run", headers=headers).json()
    _wait_for_terminal_run(client, headers, created["id"], run["id"])
    cancel = client.post(f"/api/workflows/{created['id']}/runs/{run['id']}/cancel", headers=headers)
    assert cancel.status_code == 409


def test_cancel_nonexistent_run_404s(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    resp = client.post(f"/api/workflows/{created['id']}/runs/WFRUN_nope/cancel", headers=headers)
    assert resp.status_code == 404


# --- Dashboard & notifications --------------------------------------------------

def test_workflow_dashboard_reflects_runs(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    run = client.post(f"/api/workflows/{created['id']}/run", headers=headers).json()
    _wait_for_terminal_run(client, headers, created["id"], run["id"])

    dash = client.get("/api/workflows/dashboard/summary", headers=headers, params={"repository_id": repo_id})
    assert dash.status_code == 200
    body = dash.json()
    assert body["total_workflows"] >= 1
    assert body["active_workflows"] >= 1
    assert any(r["id"] == run["id"] for r in body["recent_runs"])
    assert body["success_rate_pct"] > 0


def test_workflow_notifications_feed_includes_lifecycle_events(client, wf_repo):
    repo_id, headers = wf_repo
    created = client.post("/api/workflows", headers=headers, json=_simple_workflow_payload(repo_id)).json()
    run = client.post(f"/api/workflows/{created['id']}/run", headers=headers).json()
    _wait_for_terminal_run(client, headers, created["id"], run["id"])

    feed = client.get("/api/workflows/notifications/feed", headers=headers, params={"repository_id": repo_id})
    assert feed.status_code == 200
    actions = {n["action"] for n in feed.json()}
    assert "workflow.started" in actions
    assert "workflow.completed" in actions
    assert "workflow.notification" in actions  # from the explicit notification step


def test_scheduler_run_due_endpoint(client, wf_repo):
    repo_id, headers = wf_repo
    payload = _simple_workflow_payload(
        repo_id, trigger_type="scheduled", trigger_config={"interval_minutes": 30}, schedule_enabled=True,
    )
    created = client.post("/api/workflows", headers=headers, json=payload).json()
    assert created["schedule_next_run_at"] is not None

    resp = client.post("/api/workflows/scheduler/run-due", headers=headers)
    assert resp.status_code == 200
    # not due yet (next_run_at is ~30 min out), so nothing should start
    assert created["id"] not in " ".join(resp.json()["scheduled_runs_started"])


# --- Trigger integration with repository sync -----------------------------------

def test_repository_sync_trigger_starts_matching_workflow(client, wf_repo, monkeypatch):
    repo_id, headers = wf_repo
    payload = _simple_workflow_payload(repo_id, trigger_type="repository_sync", name="On sync")
    created = client.post("/api/workflows", headers=headers, json=payload).json()

    _mock_github_with_files(monkeypatch, _FILES)  # re-mock for the second sync call below
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.status_code == 200

    deadline = time.time() + 8
    runs = []
    while time.time() < deadline:
        runs = client.get(f"/api/workflows/{created['id']}/runs", headers=headers).json()
        if runs and runs[0]["status"] in ("completed", "failed"):
            break
        time.sleep(0.1)
    assert runs, "repository_sync trigger did not start a run"
    assert runs[0]["trigger_type"] == "repository_sync"
