"""
Endpoint-level tests for the per-user 'Bring Your Own AI API Key' feature
(app/routers/user_ai_settings.py, app/services/user_ai_settings.py).
"""


def test_unauthenticated_get_rejected(client):
    resp = client.get("/api/settings/ai")
    assert resp.status_code == 401


def test_unauthenticated_put_rejected(client):
    resp = client.put("/api/settings/ai", json={"provider": "claude", "api_key": "sk-ant-abcdefgh12345"})
    assert resp.status_code == 401


def test_unauthenticated_delete_rejected(client):
    resp = client.delete("/api/settings/ai")
    assert resp.status_code == 401


def test_get_status_when_unconfigured(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/settings/ai", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body == {"configured": False, "provider": None, "masked_key": None}


def test_save_key_then_get_status_shows_masked_only(client, auth_headers):
    headers, _ = auth_headers
    real_key = "sk-ant-api03-thisisaveryrealsecretkey000000"

    resp = client.put("/api/settings/ai", headers=headers, json={"provider": "claude", "api_key": real_key})
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is True
    assert body["provider"] == "claude"
    assert body["masked_key"] is not None
    assert real_key not in body["masked_key"]
    assert real_key not in resp.text  # the full key must never appear anywhere in the response body

    resp2 = client.get("/api/settings/ai", headers=headers)
    assert resp2.status_code == 200
    assert real_key not in resp2.text
    assert resp2.json()["provider"] == "claude"


def test_patch_updates_key(client, auth_headers):
    headers, _ = auth_headers
    client.put("/api/settings/ai", headers=headers, json={"provider": "claude", "api_key": "sk-ant-first-value-0000000"})
    resp = client.patch("/api/settings/ai", headers=headers, json={"provider": "openai", "api_key": "sk-openai-second-value-1111"})
    assert resp.status_code == 200
    assert resp.json()["provider"] == "openai"


def test_delete_key_clears_configuration(client, auth_headers):
    headers, _ = auth_headers
    client.put("/api/settings/ai", headers=headers, json={"provider": "gemini", "api_key": "gm-key-1234567890abcdef"})
    assert client.get("/api/settings/ai", headers=headers).json()["configured"] is True

    del_resp = client.delete("/api/settings/ai", headers=headers)
    assert del_resp.status_code == 204

    resp = client.get("/api/settings/ai", headers=headers)
    assert resp.json() == {"configured": False, "provider": None, "masked_key": None}


def test_invalid_provider_returns_422(client, auth_headers):
    headers, _ = auth_headers
    resp = client.put("/api/settings/ai", headers=headers, json={"provider": "bogus-provider", "api_key": "sk-ant-abcdefgh12345"})
    assert resp.status_code == 422


def test_empty_key_returns_422(client, auth_headers):
    headers, _ = auth_headers
    resp = client.put("/api/settings/ai", headers=headers, json={"provider": "claude", "api_key": ""})
    assert resp.status_code == 422


def test_missing_fields_returns_422(client, auth_headers):
    headers, _ = auth_headers
    resp = client.put("/api/settings/ai", headers=headers, json={"provider": "claude"})
    assert resp.status_code == 422


def test_user_a_cannot_see_or_affect_user_b_key(client, auth_headers, test_org):
    """IDOR check: two independently authenticated users must never see or
    influence each other's stored key — there is no id/parameter in this
    API at all, the acting user is always resolved from the auth token."""
    headers_a, _ = auth_headers

    import uuid
    username_b = f"testuser{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/auth/register", json={
        "username": username_b, "email": f"{username_b}@example.com", "password": "TestPass123",
    })
    assert resp.status_code == 201
    headers_b = {"Authorization": f"Bearer {resp.json()['access_token']}"}

    client.put("/api/settings/ai", headers=headers_a, json={"provider": "claude", "api_key": "sk-ant-user-a-secret-0000000"})

    # User B has never configured a key of their own.
    resp_b = client.get("/api/settings/ai", headers=headers_b)
    assert resp_b.json() == {"configured": False, "provider": None, "masked_key": None}

    # User B deleting "their" key must not touch user A's key.
    client.delete("/api/settings/ai", headers=headers_b)
    resp_a = client.get("/api/settings/ai", headers=headers_a)
    assert resp_a.json()["configured"] is True
    assert resp_a.json()["provider"] == "claude"


def test_key_never_appears_in_audit_log(client, auth_headers, db_session):
    """The real key material must never be written to the AuditLog table,
    even indirectly, when a personal key is saved."""
    headers, _ = auth_headers
    real_key = "sk-ant-must-never-be-logged-anywhere-999999"
    client.put("/api/settings/ai", headers=headers, json={"provider": "claude", "api_key": real_key})

    from app.models import AuditLog
    entries = db_session.query(AuditLog).all()
    assert all(real_key not in str(e.details) for e in entries)
