"""Tests for GET /api/audit-log (+ /actions) and the security-event audit
writers in app/services/security_audit.py."""
import uuid

from app.models import AuditLog, Organization, User
from app.security import hash_password


def test_audit_log_requires_admin(client, auth_headers):
    headers, _ = auth_headers  # regular user
    resp = client.get("/api/audit-log", headers=headers)
    assert resp.status_code == 403


def test_audit_log_actions_requires_admin(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/audit-log/actions", headers=headers)
    assert resp.status_code == 403


def test_login_success_creates_audit_entry(client, db_session):
    from app.rate_limit import limiter
    limiter.reset()

    username = f"loguser{uuid.uuid4().hex[:8]}"
    reg = client.post("/api/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "TestPass123",
    })
    assert reg.status_code == 201

    limiter.reset()
    resp = client.post("/api/auth/login", data={"username": username, "password": "TestPass123"})
    assert resp.status_code == 200

    entries = db_session.query(AuditLog).filter(
        AuditLog.action == "auth.login_success", AuditLog.details["username"].astext == username,
    ).all()
    assert len(entries) == 1
    assert entries[0].actor_user_id is not None
    assert entries[0].organization_id is not None


def test_login_failure_creates_audit_entry(client, db_session):
    from app.rate_limit import limiter
    limiter.reset()

    username = f"badlogin{uuid.uuid4().hex[:8]}"
    reg = client.post("/api/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "TestPass123",
    })
    assert reg.status_code == 201

    limiter.reset()
    resp = client.post("/api/auth/login", data={"username": username, "password": "WrongPassword1"})
    assert resp.status_code == 401

    entries = db_session.query(AuditLog).filter(
        AuditLog.action == "auth.login_failed", AuditLog.details["username"].astext == username,
    ).all()
    assert len(entries) == 1
    # Username matched a real account, so the failure is tied to it.
    assert entries[0].actor_user_id is not None


def test_login_failure_unknown_username_creates_audit_entry_without_actor(client, db_session):
    from app.rate_limit import limiter
    limiter.reset()

    username = f"doesnotexist{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/auth/login", data={"username": username, "password": "whatever123"})
    assert resp.status_code == 401

    entries = db_session.query(AuditLog).filter(
        AuditLog.action == "auth.login_failed", AuditLog.details["username"].astext == username,
    ).all()
    assert len(entries) == 1
    assert entries[0].actor_user_id is None


def test_register_creates_audit_entry(client, db_session):
    from app.rate_limit import limiter
    limiter.reset()

    username = f"newreg{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "TestPass123",
    })
    assert resp.status_code == 201

    entries = db_session.query(AuditLog).filter(
        AuditLog.action == "auth.register", AuditLog.details["username"].astext == username,
    ).all()
    assert len(entries) == 1
    assert entries[0].actor_user_id is not None


def test_password_change_creates_audit_entry(client, auth_headers, db_session):
    headers, username = auth_headers
    resp = client.post("/api/auth/change-password", headers=headers, json={
        "current_password": "TestPass123", "new_password": "NewTestPass456",
    })
    assert resp.status_code == 200

    entries = db_session.query(AuditLog).filter(
        AuditLog.action == "auth.password_changed", AuditLog.details["username"].astext == username,
    ).all()
    assert len(entries) == 1


def test_password_reset_flow_creates_audit_entries(client, db_session):
    from app.rate_limit import limiter
    limiter.reset()

    username = f"resetuser{uuid.uuid4().hex[:8]}"
    email = f"{username}@example.com"
    reg = client.post("/api/auth/register", json={
        "username": username, "email": email, "password": "TestPass123",
    })
    assert reg.status_code == 201

    limiter.reset()
    forgot = client.post("/api/auth/forgot-password", json={"email": email})
    assert forgot.status_code == 200
    body = forgot.json()
    assert "dev_reset_token" in body  # test env is non-production

    requested = db_session.query(AuditLog).filter(
        AuditLog.action == "auth.password_reset_requested",
        AuditLog.details["username"].astext == username,
    ).all()
    assert len(requested) == 1

    reset = client.post("/api/auth/reset-password", json={
        "token": body["dev_reset_token"], "new_password": "BrandNewPass789",
    })
    assert reset.status_code == 200

    completed = db_session.query(AuditLog).filter(
        AuditLog.action == "auth.password_reset_completed",
        AuditLog.details["username"].astext == username,
    ).all()
    assert len(completed) == 1


def test_incidents_rebuild_creates_admin_audit_entry(client, admin_headers, db_session):
    headers, username = admin_headers
    resp = client.post("/api/incidents/rebuild", headers=headers)
    assert resp.status_code == 200

    entries = db_session.query(AuditLog).filter(AuditLog.action == "admin.incidents_rebuilt").all()
    assert len(entries) > 0
    assert entries[-1].actor_user_id is not None
    assert "incident_count" in entries[-1].details


def test_admin_can_list_audit_log_for_own_org(client, admin_headers, auth_headers):
    admin_hdrs, _ = admin_headers
    user_hdrs, username = auth_headers

    # Generate at least one event tied to the regular user (already happened
    # via registration in the auth_headers fixture) and fetch it back.
    resp = client.get("/api/audit-log", headers=admin_hdrs, params={"action": "auth.register", "limit": 500})
    assert resp.status_code == 200
    body = resp.json()
    assert any(e["details"].get("username") == username for e in body)
    for entry in body:
        assert entry["action"] == "auth.register"


def test_audit_log_actions_endpoint_lists_distinct_actions(client, admin_headers):
    headers, _ = admin_headers
    resp = client.get("/api/audit-log/actions", headers=headers)
    assert resp.status_code == 200
    actions = resp.json()
    assert isinstance(actions, list)
    assert "auth.register" in actions
    assert len(actions) == len(set(actions))  # genuinely distinct


def test_audit_log_is_scoped_to_admins_own_organization(client, admin_headers, db_session):
    """An admin in a different organization must never see this org's
    audit trail — the core bug this feature fixes."""
    admin_hdrs, _ = admin_headers

    other_org = Organization(slug=f"other-org-{uuid.uuid4().hex[:8]}", name="Other Org")
    db_session.add(other_org)
    db_session.commit()
    db_session.refresh(other_org)

    other_admin_username = f"otheradmin{uuid.uuid4().hex[:8]}"
    other_admin = User(
        organization_id=other_org.id,
        username=other_admin_username,
        email=f"{other_admin_username}@example.com",
        password_hash=hash_password("OtherPass123"),
        display_name=other_admin_username,
        role="admin",
    )
    db_session.add(other_admin)
    db_session.commit()

    # A row that only exists in the "other" organization.
    marker_entry = AuditLog(
        organization_id=other_org.id,
        actor_user_id=other_admin.id,
        action="auth.login_success",
        entity_type="user",
        entity_id=other_admin.id,
        details={"username": "___cross_tenant_marker___"},
    )
    db_session.add(marker_entry)
    db_session.commit()

    resp = client.get("/api/audit-log", headers=admin_hdrs, params={"limit": 1000})
    assert resp.status_code == 200
    body = resp.json()
    assert not any(e["details"].get("username") == "___cross_tenant_marker___" for e in body)

    from app.rate_limit import limiter
    limiter.reset()
    other_login = client.post("/api/auth/login", data={
        "username": other_admin_username, "password": "OtherPass123",
    })
    assert other_login.status_code == 200
    other_token = other_login.json()["access_token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}

    resp2 = client.get("/api/audit-log", headers=other_headers, params={"limit": 1000})
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert any(e["details"].get("username") == "___cross_tenant_marker___" for e in body2)
