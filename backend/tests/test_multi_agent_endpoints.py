"""Endpoint-level tests for the AI Multi-Agent Framework
(app/routers/multi_agent.py): stateless multi-agent requests (Planner ->
Agent Coordinator -> specialist agents), the Agent Session API (multi-turn
conversation memory), run inspection, and the Multi-Agent Dashboard. Same
mocked-GitHub fixture pattern as test_repository_assistant_endpoints.py.
"""
import pytest

from tests.test_repository_intelligence_endpoints import _mock_github_with_files

_FILES = {
    "app/main.py": "import app.service\n\ndef main():\n    return app.service.run()\n",
    "app/service.py": "# Runs the core workflow\ndef run():\n    return validate_password('x')\n\n"
                      "def validate_password(pw):\n    api_key = 'sk-hardcoded12345'\n    return len(pw) > 8\n",
}


@pytest.fixture()
def agents_repo(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"agents-repo-{username}"})
    repo_id = resp.json()["id"]
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.json()["last_sync_status"] == "ok"
    return repo_id, headers


# --- Stateless multi-agent request (Agent Coordinator) --------------------------

def test_ask_agents_routes_general_question_to_repository_agent(client, agents_repo):
    repo_id, headers = agents_repo
    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                        json={"message": "how is the password validated"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["agents_used"] == ["repository"]
    assert body["status"] == "completed"
    assert body["answer"]
    assert body["plan"][0]["agent"] == "repository"


def test_ask_agents_routes_security_keyword_to_security_agent(client, agents_repo):
    repo_id, headers = agents_repo
    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                        json={"message": "is this repository secure? any vulnerabilities?"})
    assert resp.status_code == 200
    body = resp.json()
    assert "security" in body["agents_used"]


def test_ask_agents_force_agents_bypasses_keyword_routing(client, agents_repo):
    repo_id, headers = agents_repo
    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                        json={"message": "anything", "force_agents": ["code_analysis", "incident"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["agents_used"] == ["code_analysis", "incident"]


def test_ask_agents_force_agents_dedupes_and_orders(client, agents_repo):
    repo_id, headers = agents_repo
    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                        json={"message": "full report", "force_agents": ["incident", "repository", "incident"]})
    assert resp.status_code == 200
    body = resp.json()
    # Repository Agent always runs first regardless of input order; no
    # agent appears twice even though "incident" was listed twice.
    assert body["agents_used"] == ["repository", "incident"]


def test_ask_agents_rejects_unknown_forced_agent(client, agents_repo):
    repo_id, headers = agents_repo
    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                        json={"message": "hi", "force_agents": ["not_a_real_agent"]})
    assert resp.status_code == 422


def test_ask_agents_rejects_empty_message(client, agents_repo):
    repo_id, headers = agents_repo
    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers, json={"message": "   "})
    assert resp.status_code == 422


def test_ask_agents_404_unknown_repo(client, auth_headers):
    headers, _ = auth_headers
    resp = client.post("/api/repositories/REPO-doesnotexist/agents/ask", headers=headers, json={"message": "hi"})
    assert resp.status_code == 404


def test_ask_agents_requires_auth(client, agents_repo):
    repo_id, _ = agents_repo
    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", json={"message": "hi"})
    assert resp.status_code in (401, 403)


def test_ask_agents_multi_specialist_merges_answers(client, agents_repo):
    repo_id, headers = agents_repo
    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                        json={"message": "check performance and security issues"})
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["agents_used"]) >= {"security", "performance"}
    # Merged answer stitches every completed agent's contribution together.
    assert "[Security]" in body["answer"] or "[Performance]" in body["answer"]


# --- Run inspection --------------------------------------------------------------

def test_get_agent_run_returns_task_executions(client, agents_repo):
    repo_id, headers = agents_repo
    ask_resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                            json={"message": "any technical debt or hotspots?"})
    run_id = ask_resp.json()["id"]

    resp = client.get(f"/api/repositories/{repo_id}/agents/runs/{run_id}", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == run_id
    assert len(body["tasks"]) == len(body["agents_used"])
    for task in body["tasks"]:
        assert task["status"] == "completed"
        assert task["reasoning_summary"]


def test_get_agent_run_404_unknown_run(client, agents_repo):
    repo_id, headers = agents_repo
    resp = client.get(f"/api/repositories/{repo_id}/agents/runs/ARUN-doesnotexist", headers=headers)
    assert resp.status_code == 404


# --- Agent Session API (multi-turn conversation memory) -------------------------

def test_agent_session_lifecycle(client, agents_repo):
    repo_id, headers = agents_repo

    create_resp = client.post(f"/api/repositories/{repo_id}/agents/sessions", headers=headers, json={})
    assert create_resp.status_code == 201
    session_id = create_resp.json()["id"]
    assert create_resp.json()["message_count"] == 0

    msg_resp = client.post(
        f"/api/repositories/{repo_id}/agents/sessions/{session_id}/messages", headers=headers,
        json={"message": "how is the password validated"},
    )
    assert msg_resp.status_code == 200
    detail = msg_resp.json()
    assert len(detail["messages"]) == 2
    assert detail["messages"][0]["role"] == "user"
    assert detail["messages"][1]["role"] == "coordinator"
    assert detail["messages"][1]["run_id"]
    assert detail["title"] == "how is the password validated"

    second_resp = client.post(
        f"/api/repositories/{repo_id}/agents/sessions/{session_id}/messages", headers=headers,
        json={"message": "what about security issues"},
    )
    assert second_resp.status_code == 200
    assert len(second_resp.json()["messages"]) == 4

    list_resp = client.get(f"/api/repositories/{repo_id}/agents/sessions", headers=headers)
    assert list_resp.status_code == 200
    assert any(s["id"] == session_id for s in list_resp.json())

    get_resp = client.get(f"/api/repositories/{repo_id}/agents/sessions/{session_id}", headers=headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["message_count"] == 4

    del_resp = client.delete(f"/api/repositories/{repo_id}/agents/sessions/{session_id}", headers=headers)
    assert del_resp.status_code == 204
    get_after_delete = client.get(f"/api/repositories/{repo_id}/agents/sessions/{session_id}", headers=headers)
    assert get_after_delete.status_code == 404


def test_agent_session_message_rejects_empty(client, agents_repo):
    repo_id, headers = agents_repo
    create_resp = client.post(f"/api/repositories/{repo_id}/agents/sessions", headers=headers, json={})
    session_id = create_resp.json()["id"]
    resp = client.post(
        f"/api/repositories/{repo_id}/agents/sessions/{session_id}/messages", headers=headers, json={"message": " "},
    )
    assert resp.status_code == 422


def test_agent_session_404_unknown_session(client, agents_repo):
    repo_id, headers = agents_repo
    resp = client.get(f"/api/repositories/{repo_id}/agents/sessions/ASESS-doesnotexist", headers=headers)
    assert resp.status_code == 404


# --- Multi-Agent Dashboard -------------------------------------------------------

def test_agent_dashboard_reflects_runs(client, agents_repo):
    repo_id, headers = agents_repo
    client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                json={"message": "check for security vulnerabilities"})
    client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                json={"message": "any performance bottlenecks?"})

    resp = client.get(f"/api/repositories/{repo_id}/agents/dashboard", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["repository_id"] == repo_id
    assert set(body["active_agents"]) == {"repository", "code_analysis", "security", "performance", "incident", "infrastructure"}
    assert body["total_runs"] >= 2
    assert len(body["execution_timeline"]) >= 2
    assert len(body["recent_runs"]) >= 2
    agent_names_in_status = {t["agent_name"] for t in body["task_status"]}
    assert "security" in agent_names_in_status
    assert "performance" in agent_names_in_status
    for status_row in body["task_status"]:
        assert status_row["completed"] >= 0
        assert status_row["failed"] >= 0


def test_agent_dashboard_empty_repo_still_returns_active_agents(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"agents-empty-{username}"})
    repo_id = resp.json()["id"]

    dash = client.get(f"/api/repositories/{repo_id}/agents/dashboard", headers=headers)
    assert dash.status_code == 200
    body = dash.json()
    assert body["total_runs"] == 0
    assert body["execution_timeline"] == []
    assert len(body["active_agents"]) == 6
