import pytest

from tests.test_repository_intelligence_endpoints import _mock_github_with_files

_CHAIN_FILES = {
    "app/core.py": "def base():\n    pass\n",
    "app/service.py": "import app.core\n\ndef run():\n    pass\n",
    "app/api.py": "import app.service\n\ndef main():\n    return run()\n",
}


@pytest.fixture()
def chain_repo(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _CHAIN_FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"ctx-graph-repo-{username}"})
    repo_id = resp.json()["id"]
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.json()["last_sync_status"] == "ok"
    return repo_id, headers


def test_graph_overview_endpoint(client, chain_repo):
    repo_id, headers = chain_repo
    resp = client.get(f"/api/repositories/{repo_id}/graph/overview", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["file_count"] == 3
    assert any(e["type"] == "depends_on" for e in body["edges"])
    assert any(e["type"] == "calls" for e in body["edges"])


def test_graph_overview_endpoint_404_unknown_repo(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/repositories/REPO-doesnotexist/graph/overview", headers=headers)
    assert resp.status_code == 404


def test_graph_neighbors_endpoint(client, chain_repo, db_session):
    repo_id, headers = chain_repo
    from app.models import CodeFile
    service_file = db_session.query(CodeFile).filter(
        CodeFile.repository_id == repo_id, CodeFile.path == "app/service.py"
    ).first()
    resp = client.get(f"/api/repositories/{repo_id}/graph/neighbors", headers=headers,
                       params={"node_id": f"file:{service_file.id}", "depth": 1})
    assert resp.status_code == 200
    labels = {n["label"] for n in resp.json()["neighbors"]}
    assert "app/core.py" in labels


def test_graph_neighbors_endpoint_rejects_malformed_node_id(client, chain_repo):
    repo_id, headers = chain_repo
    resp = client.get(f"/api/repositories/{repo_id}/graph/neighbors", headers=headers,
                       params={"node_id": "not-a-valid-id"})
    assert resp.status_code == 422


def test_graph_path_endpoint(client, chain_repo, db_session):
    repo_id, headers = chain_repo
    from app.models import CodeFile
    core_file = db_session.query(CodeFile).filter(
        CodeFile.repository_id == repo_id, CodeFile.path == "app/core.py"
    ).first()
    api_file = db_session.query(CodeFile).filter(
        CodeFile.repository_id == repo_id, CodeFile.path == "app/api.py"
    ).first()
    resp = client.get(f"/api/repositories/{repo_id}/graph/path", headers=headers,
                       params={"from_node": f"file:{api_file.id}", "to_node": f"file:{core_file.id}"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["found"] is True
    assert body["path"][0]["label"] == "app/api.py"
    assert body["path"][-1]["label"] == "app/core.py"


def test_dependency_chain_endpoint(client, chain_repo):
    repo_id, headers = chain_repo
    resp = client.get(f"/api/repositories/{repo_id}/graph/dependency-chain", headers=headers,
                       params={"path": "app/api.py"})
    assert resp.status_code == 200
    chain_paths = {c["path"] for c in resp.json()["chain"]}
    assert chain_paths == {"app/api.py", "app/service.py", "app/core.py"}


def test_dependency_chain_endpoint_404_unknown_file(client, chain_repo):
    repo_id, headers = chain_repo
    resp = client.get(f"/api/repositories/{repo_id}/graph/dependency-chain", headers=headers,
                       params={"path": "does/not/exist.py"})
    assert resp.status_code == 404


def test_impact_graph_endpoint(client, chain_repo):
    repo_id, headers = chain_repo
    resp = client.get(f"/api/repositories/{repo_id}/graph/impact", headers=headers,
                       params={"path": "app/core.py"})
    assert resp.status_code == 200
    body = resp.json()
    node_paths = {n["path"] for n in body["nodes"]}
    assert node_paths == {"app/core.py", "app/service.py", "app/api.py"}
    assert len(body["edges"]) == 2
