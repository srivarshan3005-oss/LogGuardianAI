"""Endpoint-level tests for app/routers/infrastructure.py: connection CRUD +
test (admin-only), dashboard read endpoints (any org member), events,
deployment timeline/correlation, audit logging, and cross-organization
isolation. External Docker/Kubernetes/CI-CD are never required to be
reachable — dashboard endpoints are exercised against connections that
point at genuinely unreachable targets, which is exactly the 'unavailable'
path the feature is required to handle gracefully."""
import uuid

import pytest


def test_regular_user_cannot_create_connection(client, auth_headers):
    headers, _ = auth_headers
    resp = client.post("/api/infrastructure/connections", headers=headers,
                        json={"name": "docker", "connection_type": "docker", "config": {}})
    assert resp.status_code == 403


def test_admin_can_create_connection(client, admin_headers):
    headers, _ = admin_headers
    resp = client.post("/api/infrastructure/connections", headers=headers,
                        json={"name": "prod docker", "connection_type": "docker",
                              "config": {"base_url": "unix:///var/run/docker.sock"}, "secret": "tok"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "prod docker"
    assert body["secret_configured"] is True
    assert "secret" not in body
    assert "encrypted_secret" not in body


def test_create_connection_rejects_invalid_type(client, admin_headers):
    headers, _ = admin_headers
    resp = client.post("/api/infrastructure/connections", headers=headers,
                        json={"name": "bad", "connection_type": "ftp", "config": {}})
    assert resp.status_code == 422


def test_regular_user_can_list_but_not_see_secrets(client, admin_headers, auth_headers):
    admin_hdrs, _ = admin_headers
    client.post("/api/infrastructure/connections", headers=admin_hdrs,
                json={"name": "k8s", "connection_type": "kubernetes",
                      "config": {"api_server": "https://k8s.example.com"}, "secret": "bearer-xyz"})

    user_hdrs, _ = auth_headers
    resp = client.get("/api/infrastructure/connections", headers=user_hdrs)
    assert resp.status_code == 200
    conns = resp.json()
    assert len(conns) >= 1
    assert all("secret" not in c and "encrypted_secret" not in c for c in conns)


def test_regular_user_cannot_update_or_delete_connection(client, admin_headers, auth_headers):
    admin_hdrs, _ = admin_headers
    created = client.post("/api/infrastructure/connections", headers=admin_hdrs,
                           json={"name": "jenkins", "connection_type": "jenkins",
                                 "config": {"base_url": "https://jenkins.local", "job_names": []}}).json()

    user_hdrs, _ = auth_headers
    resp = client.patch(f"/api/infrastructure/connections/{created['id']}", headers=user_hdrs,
                         json={"name": "hacked"})
    assert resp.status_code == 403

    resp = client.delete(f"/api/infrastructure/connections/{created['id']}", headers=user_hdrs)
    assert resp.status_code == 403


def test_admin_can_update_connection(client, admin_headers):
    headers, _ = admin_headers
    created = client.post("/api/infrastructure/connections", headers=headers,
                           json={"name": "gitlab", "connection_type": "gitlab_ci",
                                 "config": {"project_id": "1"}}).json()
    resp = client.patch(f"/api/infrastructure/connections/{created['id']}", headers=headers,
                         json={"name": "gitlab-renamed", "enabled": False})
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "gitlab-renamed"
    assert body["enabled"] is False
    assert body["status"] == "disabled"


def test_admin_can_delete_connection(client, admin_headers):
    headers, _ = admin_headers
    created = client.post("/api/infrastructure/connections", headers=headers,
                           json={"name": "to-delete", "connection_type": "docker", "config": {}}).json()
    resp = client.delete(f"/api/infrastructure/connections/{created['id']}", headers=headers)
    assert resp.status_code == 204
    resp = client.get(f"/api/infrastructure/connections/{created['id']}", headers=headers)
    assert resp.status_code == 404


def test_test_connection_endpoint_returns_unavailable_for_unreachable_docker(client, admin_headers):
    headers, _ = admin_headers
    created = client.post("/api/infrastructure/connections", headers=headers,
                           json={"name": "unreachable docker", "connection_type": "docker",
                                 "config": {"base_url": "unix:///tmp/not-a-real-docker.sock"}}).json()
    resp = client.post(f"/api/infrastructure/connections/{created['id']}/test", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "unavailable"
    assert body["detail"]

    # Status is persisted on the connection itself.
    refetched = client.get(f"/api/infrastructure/connections/{created['id']}", headers=headers).json()
    assert refetched["status"] == "unavailable"
    assert refetched["last_checked_at"] is not None


def test_test_connection_regular_user_forbidden(client, admin_headers, auth_headers):
    admin_hdrs, _ = admin_headers
    created = client.post("/api/infrastructure/connections", headers=admin_hdrs,
                           json={"name": "docker", "connection_type": "docker", "config": {}}).json()
    user_hdrs, _ = auth_headers
    resp = client.post(f"/api/infrastructure/connections/{created['id']}/test", headers=user_hdrs)
    assert resp.status_code == 403


# --- Dashboard endpoints -----------------------------------------------------

def test_overview_endpoint_with_no_connections(client, db_session):
    """Uses a dedicated fresh organization/user (rather than the shared
    auth_headers org, which other tests in this module populate with
    connections) so 'zero connections configured' is actually true."""
    import uuid as _uuid

    from app.models import Organization, User
    from app.security import create_access_token, hash_password

    org = Organization(slug=f"empty-infra-org-{_uuid.uuid4().hex[:8]}", name="Empty Infra Org")
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)

    user = User(
        organization_id=org.id, username=f"emptyorguser{_uuid.uuid4().hex[:8]}",
        email=f"emptyorguser{_uuid.uuid4().hex[:8]}@example.com", password_hash=hash_password("TestPass123"),
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    headers = {"Authorization": f"Bearer {create_access_token(user.username, user.role)}"}

    resp = client.get("/api/infrastructure/overview", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_connections"] == 0
    assert body["connected_sources"] == 0
    assert body["docker"]["status"] == "unavailable"
    assert body["kubernetes"]["status"] == "unavailable"


def test_docker_endpoint_reports_unavailable_not_fake_data(client, admin_headers):
    headers, _ = admin_headers
    client.post("/api/infrastructure/connections", headers=headers,
                json={"name": "docker", "connection_type": "docker",
                      "config": {"base_url": "unix:///tmp/not-a-real-docker.sock"}})
    resp = client.get("/api/infrastructure/docker", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in ("unavailable", "degraded")
    assert body["containers"] == []


def test_kubernetes_endpoint_reports_unavailable(client, admin_headers):
    headers, _ = admin_headers
    client.post("/api/infrastructure/connections", headers=headers,
                json={"name": "k8s", "connection_type": "kubernetes",
                      "config": {"api_server": "https://127.0.0.1:1"}})
    resp = client.get("/api/infrastructure/kubernetes", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in ("unavailable", "degraded")
    assert body["pods"] == []


def test_cicd_endpoint_with_no_connections(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/infrastructure/cicd", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "unavailable"


# --- Events endpoint -----------------------------------------------------

def test_events_endpoint_org_scoped_and_paginated(client, admin_headers, db_session):
    headers, username = admin_headers
    from app.models import User
    from app.services.infrastructure import events as events_service

    admin_user = db_session.query(User).filter(User.username == username).first()
    for i in range(5):
        events_service.record_event(
            db_session, organization_id=admin_user.organization_id, source="docker",
            event_type="container_restart", severity="warning",
        )
    resp = client.get("/api/infrastructure/events", headers=headers, params={"limit": 2})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] >= 5
    assert len(body["items"]) == 2


def test_events_endpoint_filters_by_severity(client, admin_headers, db_session):
    headers, username = admin_headers
    from app.models import User
    from app.services.infrastructure import events as events_service

    admin_user = db_session.query(User).filter(User.username == username).first()
    events_service.record_event(db_session, organization_id=admin_user.organization_id,
                                 source="docker", event_type="container_restart", severity="critical")
    resp = client.get("/api/infrastructure/events", headers=headers, params={"severity": "critical"})
    assert resp.status_code == 200
    body = resp.json()
    assert all(e["severity"] == "critical" for e in body["items"])


# --- Deployment timeline & correlation -----------------------------------------------------

def test_deployment_timeline_and_correlation(client, admin_headers, db_session):
    headers, username = admin_headers
    from app.models import User
    from app.services.infrastructure import events as events_service

    admin_user = db_session.query(User).filter(User.username == username).first()
    dep = events_service.record_event(
        db_session, organization_id=admin_user.organization_id, source="github_actions",
        event_type="deployment", severity="info", status="success", commit_sha="deadbeef1234",
        message="deploy v1.2.3",
    )
    events_service.record_event(
        db_session, organization_id=admin_user.organization_id, source="docker",
        event_type="container_restart", severity="critical", message="post-deploy crash",
    )

    resp = client.get("/api/infrastructure/deployments/timeline", headers=headers)
    assert resp.status_code == 200
    timeline = resp.json()
    assert len(timeline) >= 1
    entry = next(e for e in timeline if e["id"] == dep.id)
    assert entry["correlated_events"]  # the critical restart within the correlation window

    resp = client.get(f"/api/infrastructure/deployments/{dep.id}/correlation", headers=headers)
    assert resp.status_code == 200
    correlation = resp.json()
    assert correlation["found"] is True
    assert correlation["evidence"]  # correlation must cite evidence, not just assert causation


def test_correlation_404_for_unknown_event(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/infrastructure/deployments/IEV-doesnotexist/correlation", headers=headers)
    assert resp.status_code == 404


# --- Audit logging -----------------------------------------------------

def test_connection_lifecycle_is_audit_logged(client, admin_headers, db_session):
    headers, username = admin_headers
    created = client.post("/api/infrastructure/connections", headers=headers,
                           json={"name": "audited-conn", "connection_type": "docker", "config": {}}).json()
    client.patch(f"/api/infrastructure/connections/{created['id']}", headers=headers, json={"name": "renamed"})
    client.post(f"/api/infrastructure/connections/{created['id']}/test", headers=headers)
    client.delete(f"/api/infrastructure/connections/{created['id']}", headers=headers)

    from app.models import AuditLog
    actions = {
        row.action for row in db_session.query(AuditLog)
        .filter(AuditLog.entity_id == created["id"]).all()
    }
    assert "infrastructure.connection.created" in actions
    assert "infrastructure.connection.updated" in actions
    assert "infrastructure.connection.tested" in actions
    assert "infrastructure.connection.deleted" in actions


# --- Cross-organization isolation -----------------------------------------------------

def test_cross_organization_isolation_for_connections_and_events(client, admin_headers, db_session):
    headers, username = admin_headers
    conn = client.post("/api/infrastructure/connections", headers=headers,
                        json={"name": "org-a-secret-conn", "connection_type": "docker", "config": {}}).json()

    from app.models import Organization, User
    from app.security import create_access_token, hash_password
    from app.services.infrastructure import events as events_service

    admin_user = db_session.query(User).filter(User.username == username).first()
    org_event = events_service.record_event(
        db_session, organization_id=admin_user.organization_id, source="docker", event_type="build",
    )

    other_org = Organization(slug=f"infra-outsider-{uuid.uuid4().hex[:8]}", name="Outsider Org")
    db_session.add(other_org)
    db_session.commit()
    db_session.refresh(other_org)

    outsider = User(
        organization_id=other_org.id, username=f"infraoutsider{uuid.uuid4().hex[:8]}",
        email=f"infraoutsider{uuid.uuid4().hex[:8]}@example.com", password_hash=hash_password("TestPass123"),
        role="admin",
    )
    db_session.add(outsider)
    db_session.commit()
    db_session.refresh(outsider)
    outsider_headers = {"Authorization": f"Bearer {create_access_token(outsider.username, outsider.role)}"}

    # Connection: not found, not forbidden — existence isn't leaked across orgs.
    resp = client.get(f"/api/infrastructure/connections/{conn['id']}", headers=outsider_headers)
    assert resp.status_code == 404
    resp = client.patch(f"/api/infrastructure/connections/{conn['id']}", headers=outsider_headers, json={"name": "x"})
    assert resp.status_code == 404
    resp = client.delete(f"/api/infrastructure/connections/{conn['id']}", headers=outsider_headers)
    assert resp.status_code == 404
    resp = client.post(f"/api/infrastructure/connections/{conn['id']}/test", headers=outsider_headers)
    assert resp.status_code == 404

    # It never shows up in the outsider's own connection list.
    resp = client.get("/api/infrastructure/connections", headers=outsider_headers)
    assert conn["id"] not in [c["id"] for c in resp.json()]

    # Events: the outsider's own event list must not include org A's event.
    resp = client.get("/api/infrastructure/events", headers=outsider_headers)
    assert org_event.id not in [e["id"] for e in resp.json()["items"]]

    # Correlation endpoint: also not found for another org's deployment event.
    resp = client.get(f"/api/infrastructure/deployments/{org_event.id}/correlation", headers=outsider_headers)
    assert resp.status_code == 404
