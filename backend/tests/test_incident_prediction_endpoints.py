from datetime import datetime, timedelta

import pytest

from app.models import FileCommit
from tests.test_repository_intelligence_endpoints import _mock_github_with_files

_PRED_FILES = {
    "app/main.py": "import app.utils\n\ndef main():\n    return helper()\n",
    "app/utils.py": (
        "def helper():\n    return 1\n\n\n"
        "def risky():\n    password = \"hunter2super\"\n    os.system(cmd)\n    return password\n"
    ),
}


@pytest.fixture()
def prediction_repo(client, auth_headers, db_session, monkeypatch):
    """Syncs a repo through the real (mocked-GitHub) sync flow, then seeds a
    couple of FileCommit rows directly — commit-history sync hits GitHub's
    commit API separately from tree/content sync, so this mirrors what
    running `POST /commits/sync` against a real repo would populate."""
    _mock_github_with_files(monkeypatch, _PRED_FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"pred-repo-{username}"})
    repo_id = resp.json()["id"]
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.json()["last_sync_status"] == "ok"

    now = datetime.utcnow()
    for i in range(3):
        db_session.add(FileCommit(
            repository_id=repo_id, path="app/utils.py", sha=f"pred-c{i}",
            author_name="Ada", author_email="ada@example.com", message="Fix crash bug",
            committed_at=now - timedelta(days=i),
        ))
    db_session.add(FileCommit(
        repository_id=repo_id, path="app/main.py", sha="pred-c-main",
        author_name="Ada", author_email="ada@example.com", message="Add feature",
        committed_at=now - timedelta(days=1),
    ))
    db_session.commit()
    return repo_id, headers


def test_prediction_dashboard_endpoint_returns_full_payload(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/dashboard", headers=headers)
    assert resp.status_code == 200
    body = resp.json()

    assert body["repository_id"] == repo_id
    assert "score" in body["repository_risk"]
    assert "severity" in body["repository_risk"]
    assert isinstance(body["file_risks"], list)
    assert isinstance(body["module_risks"], list)
    assert isinstance(body["predicted_incidents"], list)
    assert "hotspots" in body["hotspot_predictions"]
    assert isinstance(body["dependency_risks"], list)
    assert "commit_activity" in body["trends"]
    assert isinstance(body["security_findings"], list)
    assert isinstance(body["recommendations"], list) and len(body["recommendations"]) >= 1
    assert "disclaimer" in body


def test_prediction_dashboard_flags_security_finding_in_risky_file(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/dashboard", headers=headers)
    findings = resp.json()["security_findings"]
    patterns = {f["pattern"] for f in findings}
    assert "hardcoded_secret" in patterns or "shell_injection" in patterns


def test_prediction_dashboard_requires_auth(client, prediction_repo):
    repo_id, _headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/dashboard")
    assert resp.status_code in (401, 403)


def test_prediction_dashboard_404_for_unknown_repo(client, auth_headers):
    headers, _username = auth_headers
    resp = client.get("/api/repositories/REPO-doesnotexist/predictions/dashboard", headers=headers)
    assert resp.status_code == 404


def test_repository_risk_endpoint(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/risk", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert 0.0 <= body["score"] <= 100.0
    assert body["severity"] in ("low", "medium", "high", "critical")
    assert "disclaimer" in body


def test_file_risk_endpoint_returns_scored_files(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/files/risk", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    paths = {f["path"] for f in body}
    assert "app/utils.py" in paths


def test_file_risk_endpoint_filters_by_min_severity(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/files/risk",
                       headers=headers, params={"min_severity": "critical"})
    assert resp.status_code == 200
    for f in resp.json():
        assert f["severity"] == "critical"


def test_module_risk_endpoint(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/modules/risk", headers=headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_predicted_incidents_endpoint(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/incidents", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    if body:
        assert "root_cause_factors" in body[0]
        assert "recommended_actions" in body[0]


def test_hotspot_predictions_endpoint(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/hotspots", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert "hotspots" in body
    assert "commit_data_available" in body


def test_dependency_risk_endpoint(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/dependencies/risk", headers=headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_prediction_trends_endpoint(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/trends", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert "commit_activity" in body
    assert "contributor_trend" in body
    assert "accelerating_files" in body


def test_prediction_trends_endpoint_accepts_weeks_param(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/trends",
                       headers=headers, params={"weeks": 6})
    assert resp.status_code == 200


def test_security_findings_endpoint(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/security", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    assert any(f["path"] == "app/utils.py" for f in body)


def test_prediction_recommendations_endpoint(client, prediction_repo):
    repo_id, headers = prediction_repo
    resp = client.get(f"/api/repositories/{repo_id}/predictions/recommendations", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list) and len(body) >= 1
    for rec in body:
        assert rec["category"] in ("preventive", "refactoring", "testing", "documentation", "performance", "security")
