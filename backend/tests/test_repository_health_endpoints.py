import pytest

from tests.test_repository_intelligence_endpoints import _mock_github_with_files

_HEALTH_FILES = {
    "app/main.py": "import app.utils\n\ndef main():\n    return helper()\n",
    "app/utils.py": "def helper():\n    return 1\n\n\ndef orphan():\n    pass\n",
}


@pytest.fixture()
def health_repo(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _HEALTH_FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"health-repo-{username}"})
    repo_id = resp.json()["id"]
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.json()["last_sync_status"] == "ok"
    return repo_id, headers


def test_health_dashboard_endpoint_returns_full_payload(client, health_repo):
    repo_id, headers = health_repo
    resp = client.get(f"/api/repositories/{repo_id}/health", headers=headers)
    assert resp.status_code == 200
    body = resp.json()

    assert body["repository_id"] == repo_id
    assert body["metrics"]["file_count"] == 2
    assert "language_breakdown" in body["metrics"]
    assert isinstance(body["largest_files"], list)
    assert isinstance(body["most_complex_files"], list)
    assert "density_ratio" in body["dependency_density"]
    assert isinstance(body["circular_dependencies"], list)
    assert isinstance(body["duplicate_symbols"], list)
    assert isinstance(body["unused_symbols"], list)
    assert isinstance(body["dead_symbols"], list)
    assert "hotspots" in body["hotspots"]
    assert "commit_data_available" in body["hotspots"]
    assert 0.0 <= body["quality_score"]["score"] <= 100.0
    assert body["quality_score"]["grade"] in ("A", "B", "C", "D", "F", "N/A")
    assert isinstance(body["recommendations"], list) and len(body["recommendations"]) >= 1


def test_health_dashboard_endpoint_flags_orphan_function(client, health_repo):
    repo_id, headers = health_repo
    resp = client.get(f"/api/repositories/{repo_id}/health", headers=headers)
    unused_names = {u["name"] for u in resp.json()["unused_symbols"]}
    assert "orphan" in unused_names
    assert "helper" not in unused_names


def test_health_dashboard_endpoint_404_unknown_repo(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/repositories/REPO-doesnotexist/health", headers=headers)
    assert resp.status_code == 404


def test_health_dashboard_endpoint_requires_auth(client, health_repo):
    repo_id, _ = health_repo
    resp = client.get(f"/api/repositories/{repo_id}/health")
    assert resp.status_code == 401


def test_health_dashboard_endpoint_on_unsynced_repository(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _HEALTH_FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"health-unsynced-{username}"})
    repo_id = resp.json()["id"]

    health_resp = client.get(f"/api/repositories/{repo_id}/health", headers=headers)
    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["metrics"]["file_count"] == 0
    assert body["quality_score"]["grade"] == "N/A"
    assert body["recommendations"][0]["severity"] == "info"
