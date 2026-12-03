"""Integration tests for Phase 1's new surfaces: the full AIResponse contract
via /analysis, /runbook, /chat, /comms, plus governance and audit endpoints."""

import pytest


@pytest.fixture(autouse=True)
def _incidents_built_from_seeded_logs(client, admin_headers):
    """Incidents are no longer created implicitly at startup (only by log ingest or the admin rebuild endpoint),
    so build them explicitly through the real admin API from the demo logs seeded for the default organisation."""
    resp = client.post("/api/incidents/rebuild", headers=admin_headers[0])
    assert resp.status_code == 200, resp.text


def _get_any_incident_id(client, headers):
    resp = client.get("/api/incidents/", headers=headers)
    assert resp.status_code == 200
    incidents = resp.json()
    assert len(incidents) > 0, "seed data should have produced at least one incident"
    return incidents[0]["id"]


def test_analysis_returns_full_ai_response_contract(client, auth_headers):
    headers, _ = auth_headers
    incident_id = _get_any_incident_id(client, headers)

    resp = client.get(f"/api/incidents/{incident_id}/analysis", headers=headers)
    assert resp.status_code == 200
    body = resp.json()

    # Original fields (backward compatibility)
    for key in ["root_cause", "severity", "business_impact", "affected_services", "fix",
                "code_suggestion", "prevention", "recovery_steps", "eta", "confidence", "source"]:
        assert key in body, f"missing original field: {key}"

    # Full Phase 1 contract fields
    for key in ["what_happened", "why_it_happened", "technical_impact", "alternative_fixes",
                "reasoning_summary", "assumptions", "limitations", "related_incidents",
                "related_documentation", "difficulty_level", "estimated_fix_time", "provider",
                "evidence"]:
        assert key in body, f"missing contract field: {key}"

    assert body["reasoning_summary"] != ""
    assert isinstance(body["assumptions"], list)
    assert isinstance(body["limitations"], list)
    assert isinstance(body["evidence"], list)
    assert len(body["evidence"]) > 0, "heuristic analysis should always cite at least one evidence item"
    assert body["evidence"][0]["reference"], "evidence items must carry a real reference, not be empty placeholders"
    assert 0 <= body["confidence"] <= 100


def test_analysis_affected_services_has_no_duplicates(client, auth_headers):
    headers, _ = auth_headers
    incident_id = _get_any_incident_id(client, headers)
    resp = client.get(f"/api/incidents/{incident_id}/analysis?refresh=true", headers=headers)
    services = resp.json()["affected_services"]
    assert len(services) == len(set(services))


def test_analysis_is_cached_on_second_call(client, auth_headers):
    headers, _ = auth_headers
    incident_id = _get_any_incident_id(client, headers)
    first = client.get(f"/api/incidents/{incident_id}/analysis", headers=headers).json()
    second = client.get(f"/api/incidents/{incident_id}/analysis", headers=headers).json()
    assert first["root_cause"] == second["root_cause"]


def test_runbook_returns_steps(client, auth_headers):
    headers, _ = auth_headers
    incident_id = _get_any_incident_id(client, headers)
    resp = client.post(f"/api/incidents/{incident_id}/runbook", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert "steps" in body and len(body["steps"]) > 0
    assert "provider" in body


def test_comms_without_enhance_uses_template(client, auth_headers):
    headers, _ = auth_headers
    incident_id = _get_any_incident_id(client, headers)
    resp = client.post(f"/api/incidents/{incident_id}/comms", headers=headers,
                        json={"channel": "slack", "enhance": False})
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "template"
    assert "message" in body


def test_comms_invalid_channel_rejected(client, auth_headers):
    headers, _ = auth_headers
    incident_id = _get_any_incident_id(client, headers)
    resp = client.post(f"/api/incidents/{incident_id}/comms", headers=headers,
                        json={"channel": "not-a-real-channel", "enhance": False})
    assert resp.status_code == 400


def test_chat_returns_reply_with_provider(client, auth_headers):
    headers, _ = auth_headers
    resp = client.post("/api/chat/", headers=headers, json={"message": "What's broken?"})
    assert resp.status_code == 200
    body = resp.json()
    assert "reply" in body and "source" in body and "provider" in body


def test_ai_governance_get_and_patch(client, auth_headers, admin_headers):
    headers, _ = auth_headers
    admin, _ = admin_headers
    resp = client.get("/api/settings/ai-governance", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["effective_external_ai_allowed"] is True  # default
    assert resp.json()["has_consent"] is False  # no consent recorded yet for this fresh user's org

    # Reading the settings is fine for any authenticated user, but mutating
    # organization-wide AI governance policy is admin-only — a regular user
    # must be rejected (see test_ai_governance_patch_requires_admin below).
    patch_resp = client.patch("/api/settings/ai-governance", headers=admin,
                               json={"allow_external_ai": False, "give_consent": True})
    assert patch_resp.status_code == 200
    body = patch_resp.json()
    assert body["allow_external_ai"] is False
    assert body["effective_external_ai_allowed"] is False
    assert body["consent_given_at"] is not None
    assert body["has_consent"] is True

    reset_resp = client.patch("/api/settings/ai-governance", headers=admin, json={"reset_to_default": True})
    assert reset_resp.json()["effective_external_ai_allowed"] is True
    assert reset_resp.json()["has_consent"] is True  # reset only clears allow/allowed_providers, not consent history


def test_ai_governance_patch_requires_admin(client, auth_headers):
    """A regular (non-admin) user must not be able to change org-wide AI
    governance policy — e.g. silently re-enabling external AI providers
    for every other user sharing their organization."""
    headers, _ = auth_headers
    resp = client.patch("/api/settings/ai-governance", headers=headers, json={"allow_external_ai": False})
    assert resp.status_code == 403


def test_provider_status_endpoint(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/ai/providers/status", headers=headers)
    assert resp.status_code == 200
    names = {p["name"] for p in resp.json()}
    assert names == {"claude", "openai", "gemini", "heuristic"}
    heuristic = next(p for p in resp.json() if p["name"] == "heuristic")
    assert heuristic["configured"] is True  # always true by design


def test_audit_log_requires_admin(client, auth_headers):
    headers, _ = auth_headers  # regular user
    resp = client.get("/api/audit-log", headers=headers)
    assert resp.status_code == 403


def test_ai_request_creates_audit_entry(client, auth_headers, db_session):
    headers, _ = auth_headers
    incident_id = _get_any_incident_id(client, headers)
    client.post("/api/chat/", headers=headers, json={"message": "test audit trail"})

    from app.models import AuditLog
    entries = db_session.query(AuditLog).filter(AuditLog.action == "ai.request").all()
    assert len(entries) > 0
    assert any(e.details.get("task") == "chat" for e in entries)


def test_every_ai_task_persists_a_structured_ai_response_record(client, auth_headers, db_session):
    """Audit fix: previously only incident analysis wrote a row to
    ai_responses — chat/runbook/comms silently didn't, despite the model's
    own docstring claiming otherwise. This locks in the fix."""
    headers, _ = auth_headers
    incident_id = _get_any_incident_id(client, headers)

    from app.models import AIResponseRecord

    before = db_session.query(AIResponseRecord).count()

    client.post("/api/chat/", headers=headers, json={"message": "persistence check"})
    client.post(f"/api/incidents/{incident_id}/runbook", headers=headers)
    client.post(f"/api/incidents/{incident_id}/comms", headers=headers, json={"channel": "slack", "enhance": True})

    after = db_session.query(AIResponseRecord).count()
    all_tasks = {r.task for r in db_session.query(AIResponseRecord).all()}

    assert after > before, "chat/runbook/comms should each create a new ai_responses row"
    assert "chat" in all_tasks
    assert "runbook" in all_tasks
    assert "comms" in all_tasks
