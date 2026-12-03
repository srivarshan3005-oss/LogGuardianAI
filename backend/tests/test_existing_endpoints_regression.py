"""
Regression suite: every endpoint that existed before Phase 1 must still work
exactly as before. These tests are deliberately about behavior that predates
this phase, not new functionality — new functionality has its own test files.
"""


def test_register_and_login_flow(client):
    from app.rate_limit import limiter
    limiter.reset()
    import uuid
    username = f"reguser{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "TestPass123",
    })
    assert resp.status_code == 201
    body = resp.json()
    assert "access_token" in body and "refresh_token" in body
    assert body["role"] == "user"

    login_resp = client.post("/api/auth/login", data={"username": username, "password": "TestPass123"})
    assert login_resp.status_code == 200
    assert "access_token" in login_resp.json()


def test_login_wrong_password_rejected(client):
    from app.rate_limit import limiter
    limiter.reset()
    import uuid
    username = f"wrongpw{uuid.uuid4().hex[:8]}"
    client.post("/api/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "TestPass123",
    })
    resp = client.post("/api/auth/login", data={"username": username, "password": "WrongPassword"})
    assert resp.status_code == 401


def test_me_endpoint_requires_auth(client):
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


def test_logs_listing(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/logs/?limit=5", headers=headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_uploaded_logs_get_organization_id(client, auth_headers, db_session):
    """Audit fix: log upload endpoints previously never set organization_id
    at all on newly created rows (only seeded demo data did) — a real gap
    for the actual, user-facing upload feature."""
    headers, _ = auth_headers
    resp = client.post("/api/logs/upload/text", headers=headers, json={
        "text": "2026-01-01T00:00:00Z [ERROR] test-org-service: OrgIdRegressionCheck failure",
    })
    assert resp.status_code == 200
    assert resp.json()["ingested"] == 1

    from app.models import LogEntry
    entry = db_session.query(LogEntry).filter(LogEntry.message.like("%OrgIdRegressionCheck%")).first()
    assert entry is not None
    assert entry.organization_id is not None


def test_dashboard_stats_shape_unchanged(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/dashboard/stats", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    for key in ["total_logs", "critical", "warnings", "errors", "incidents", "resolved", "pending"]:
        assert key in body


def test_knowledge_base_listing(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/knowledge-base/?limit=3", headers=headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_reports_markdown(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/reports/markdown", headers=headers)
    assert resp.status_code == 200
    assert "Incident" in resp.text


def test_health_endpoint_is_public(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_incidents_rebuild_requires_admin(client, auth_headers):
    headers, _ = auth_headers  # regular user, not admin
    resp = client.post("/api/incidents/rebuild", headers=headers)
    assert resp.status_code == 403


def test_root_endpoint(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.json()["status"] == "running"


def test_repository_intelligence_routes_unaffected_by_assistant_router(client, auth_headers):
    """The AI Repository Assistant router shares the /api/repositories/{repo_id}
    prefix with every other Repository Intelligence router. Guard against
    route-ordering regressions: the plain single-segment GET/detail route
    must still resolve to the repository lookup, not get shadowed."""
    headers, _ = auth_headers
    resp = client.get("/api/repositories/REPO-doesnotexist", headers=headers)
    assert resp.status_code == 404
    resp2 = client.get("/api/repositories", headers=headers)
    assert resp2.status_code == 200
