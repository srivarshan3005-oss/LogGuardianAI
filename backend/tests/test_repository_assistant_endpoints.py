"""
Endpoint-level tests for the AI Repository Assistant
(app/routers/repository_assistant.py): stateless Q&A, the AI Context
Builder, architecture understanding, intelligent suggestions, navigation,
and the multi-turn conversation API. Mocked GitHub integration, same
pattern as test_repository_intelligence_endpoints.py.
"""
import pytest

from tests.test_repository_intelligence_endpoints import _mock_github_with_files

_FILES = {
    "app/main.py": "import app.service\n\ndef main():\n    return app.service.run()\n",
    "app/service.py": "# Runs the core workflow\ndef run():\n    return validate_password('x')\n\n"
                      "def validate_password(pw):\n    return len(pw) > 8\n",
}


@pytest.fixture()
def assistant_repo(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"assistant-repo-{username}"})
    repo_id = resp.json()["id"]
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.json()["last_sync_status"] == "ok"
    return repo_id, headers


# --- Repository Q&A (stateless) --------------------------------------------------

def test_ask_endpoint_answers_with_citations(client, assistant_repo):
    repo_id, headers = assistant_repo
    resp = client.post(f"/api/repositories/{repo_id}/assistant/ask", headers=headers,
                        json={"question": "how is the password validated"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "heuristic"
    assert body["provider"] == "heuristic"
    assert any(f["path"] == "app/service.py" for f in body["cited_files"])
    assert body["confidence"] > 0


def test_ask_endpoint_rejects_empty_question(client, assistant_repo):
    repo_id, headers = assistant_repo
    resp = client.post(f"/api/repositories/{repo_id}/assistant/ask", headers=headers, json={"question": "   "})
    assert resp.status_code == 422


def test_ask_endpoint_404_unknown_repo(client, auth_headers):
    headers, _ = auth_headers
    resp = client.post("/api/repositories/REPO-doesnotexist/assistant/ask", headers=headers,
                        json={"question": "hello"})
    assert resp.status_code == 404


def test_ask_endpoint_requires_auth(client, assistant_repo):
    repo_id, _ = assistant_repo
    resp = client.post(f"/api/repositories/{repo_id}/assistant/ask", json={"question": "hello"})
    assert resp.status_code == 401


def test_ask_endpoint_focused_on_path(client, assistant_repo):
    repo_id, headers = assistant_repo
    resp = client.post(f"/api/repositories/{repo_id}/assistant/ask", headers=headers,
                        json={"question": "what does this do", "path": "app/service.py"})
    assert resp.status_code == 200
    assert any(f["path"] == "app/service.py" for f in resp.json()["cited_files"])


# --- AI Context Builder --------------------------------------------------------

def test_context_endpoint_combines_signals(client, assistant_repo):
    repo_id, headers = assistant_repo
    resp = client.get(f"/api/repositories/{repo_id}/assistant/context", headers=headers,
                       params={"q": "password validation", "path": "app/service.py"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["focused_file"]["path"] == "app/service.py"
    assert body["metrics"]["file_count"] == 2
    assert any(h["path"] == "app/service.py" for h in body["semantic_hits"])


# --- Architecture Understanding -------------------------------------------------

def test_architecture_endpoint(client, assistant_repo):
    repo_id, headers = assistant_repo
    resp = client.get(f"/api/repositories/{repo_id}/assistant/architecture", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert any(m["name"] == "app" for m in body["modules"])
    assert any(e["path"] == "app/main.py" for e in body["entrypoints"])


def test_architecture_endpoint_404_unknown_repo(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/repositories/REPO-doesnotexist/assistant/architecture", headers=headers)
    assert resp.status_code == 404


# --- Intelligent Suggestions -----------------------------------------------------

def test_suggestions_endpoint_repo_wide(client, assistant_repo):
    repo_id, headers = assistant_repo
    resp = client.get(f"/api/repositories/{repo_id}/assistant/suggestions", headers=headers)
    assert resp.status_code == 200
    categories = {s["category"] for s in resp.json()["suggestions"]}
    assert "missing_tests" in categories


def test_suggestions_endpoint_focused_on_path(client, assistant_repo):
    repo_id, headers = assistant_repo
    resp = client.get(f"/api/repositories/{repo_id}/assistant/suggestions", headers=headers,
                       params={"path": "app/service.py"})
    assert resp.status_code == 200
    categories = {s["category"] for s in resp.json()["suggestions"]}
    assert "impacted_files" in categories


# --- Intelligent Navigation -----------------------------------------------------

def test_assistant_navigate_endpoint_matches_navigate_engine(client, assistant_repo):
    repo_id, headers = assistant_repo
    resp = client.get(f"/api/repositories/{repo_id}/assistant/navigate", headers=headers,
                       params={"q": "where is validate_password defined"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["intent"] == "find_definition"
    assert body["results"][0]["name"] == "validate_password"


# --- Assistant Conversation API (multi-turn) --------------------------------------

def test_conversation_lifecycle(client, assistant_repo):
    repo_id, headers = assistant_repo

    create_resp = client.post(f"/api/repositories/{repo_id}/assistant/conversations", headers=headers, json={})
    assert create_resp.status_code == 201
    conv = create_resp.json()
    assert conv["message_count"] == 0

    list_resp = client.get(f"/api/repositories/{repo_id}/assistant/conversations", headers=headers)
    assert list_resp.status_code == 200
    assert any(c["id"] == conv["id"] for c in list_resp.json())

    msg_resp = client.post(
        f"/api/repositories/{repo_id}/assistant/conversations/{conv['id']}/messages",
        headers=headers, json={"message": "how is the password validated"},
    )
    assert msg_resp.status_code == 200
    detail = msg_resp.json()
    assert detail["message_count"] == 2
    assert detail["messages"][0]["role"] == "user"
    assert detail["messages"][1]["role"] == "assistant"
    assert detail["title"] == "how is the password validated"
    assert any(c.get("path") == "app/service.py" for c in detail["messages"][1]["citations"])

    # Second turn — prior history should be available as context memory
    # (the orchestrator receives it; we just verify the conversation grows
    # and the API doesn't require re-sending prior turns).
    msg_resp_2 = client.post(
        f"/api/repositories/{repo_id}/assistant/conversations/{conv['id']}/messages",
        headers=headers, json={"message": "what does main do"},
    )
    assert msg_resp_2.status_code == 200
    assert msg_resp_2.json()["message_count"] == 4

    get_resp = client.get(f"/api/repositories/{repo_id}/assistant/conversations/{conv['id']}", headers=headers)
    assert get_resp.status_code == 200
    assert len(get_resp.json()["messages"]) == 4

    del_resp = client.delete(f"/api/repositories/{repo_id}/assistant/conversations/{conv['id']}", headers=headers)
    assert del_resp.status_code == 204

    get_after_delete = client.get(f"/api/repositories/{repo_id}/assistant/conversations/{conv['id']}", headers=headers)
    assert get_after_delete.status_code == 404


def test_post_message_rejects_empty(client, assistant_repo):
    repo_id, headers = assistant_repo
    conv = client.post(f"/api/repositories/{repo_id}/assistant/conversations", headers=headers, json={}).json()
    resp = client.post(
        f"/api/repositories/{repo_id}/assistant/conversations/{conv['id']}/messages",
        headers=headers, json={"message": "   "},
    )
    assert resp.status_code == 422


def test_get_conversation_404_unknown(client, assistant_repo):
    repo_id, headers = assistant_repo
    resp = client.get(f"/api/repositories/{repo_id}/assistant/conversations/CONV-doesnotexist", headers=headers)
    assert resp.status_code == 404


def test_conversation_scoped_to_its_repository(client, assistant_repo, auth_headers, monkeypatch):
    """A conversation created under one repository must not be reachable
    through a different repository's URL, even if both belong to the same
    org/user."""
    repo_id, headers = assistant_repo
    conv = client.post(f"/api/repositories/{repo_id}/assistant/conversations", headers=headers, json={}).json()

    _mock_github_with_files(monkeypatch, _FILES)
    other_resp = client.post("/api/repositories", headers=headers,
                              json={"owner": "octocat", "name": f"assistant-repo-other-{id(conv)}"})
    other_repo_id = other_resp.json()["id"]
    client.post(f"/api/repositories/{other_repo_id}/sync", headers=headers)

    resp = client.get(f"/api/repositories/{other_repo_id}/assistant/conversations/{conv['id']}", headers=headers)
    assert resp.status_code == 404


# --- LLM-backed path (provider chain) ---------------------------------------------

class _FakeConfiguredProvider:
    def __init__(self, raw_text):
        self._raw_text = raw_text

    def is_configured(self):
        return True

    async def complete(self, *, system, prompt, max_tokens=800, context=None):
        return self._raw_text


def test_ask_endpoint_uses_provider_answer_when_configured(client, assistant_repo, monkeypatch):
    import json as _json
    from app.ai.providers import routing_policy

    fake_json = _json.dumps({
        "answer": "The service validates passwords in run().",
        "cited_files": ["app/service.py"],
        "cited_symbols": ["validate_password"],
        "confidence": 88,
    })
    monkeypatch.setitem(routing_policy.PROVIDERS, "claude", _FakeConfiguredProvider(fake_json))

    repo_id, headers = assistant_repo
    resp = client.post(f"/api/repositories/{repo_id}/assistant/ask", headers=headers,
                        json={"question": "how is the password validated"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "claude"
    assert body["source"] == "ai"
    assert body["confidence"] == 88
    assert body["answer"] == "The service validates passwords in run()."
    assert any(f["path"] == "app/service.py" for f in body["cited_files"])
    assert any(s["name"] == "validate_password" for s in body["cited_symbols"])


def test_ask_endpoint_falls_back_to_heuristic_on_unusable_provider_output(client, assistant_repo, monkeypatch):
    from app.ai.providers import routing_policy

    monkeypatch.setitem(routing_policy.PROVIDERS, "claude", _FakeConfiguredProvider("not valid json at all"))

    repo_id, headers = assistant_repo
    resp = client.post(f"/api/repositories/{repo_id}/assistant/ask", headers=headers,
                        json={"question": "how is the password validated"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "heuristic"
    assert body["source"] == "heuristic"
    assert any(f["path"] == "app/service.py" for f in body["cited_files"])


def test_ask_endpoint_ignores_fabricated_citations_from_provider(client, assistant_repo, monkeypatch):
    """The model is instructed to cite only real paths/names, but the
    orchestrator must not trust that blindly — anything it echoes that
    isn't actually in the context bundle must be dropped, not surfaced as a
    citation to a file that was never indexed."""
    import json as _json
    from app.ai.providers import routing_policy

    fake_json = _json.dumps({
        "answer": "Answer referencing a file that was never in context.",
        "cited_files": ["totally/made/up.py"],
        "cited_symbols": ["not_a_real_symbol"],
        "confidence": 95,
    })
    monkeypatch.setitem(routing_policy.PROVIDERS, "claude", _FakeConfiguredProvider(fake_json))

    repo_id, headers = assistant_repo
    resp = client.post(f"/api/repositories/{repo_id}/assistant/ask", headers=headers,
                        json={"question": "how is the password validated"})
    assert resp.status_code == 200
    body = resp.json()
    assert all(f["path"] != "totally/made/up.py" for f in body["cited_files"])
    assert all(s["name"] != "not_a_real_symbol" for s in body["cited_symbols"])
