"""
Phase 7 — cross-tenant log/incident subsystem (IDOR) regression tests.

Before this fix, the entire legacy log/incident/dashboard subsystem
(incidents.py, analysis.py, comms.py, chat.py, dashboard.py, reports.py,
knowledge_base.py, and the search endpoint in logs.py) queried LogEntry,
Incident, and KnowledgeBaseEntry with zero organization filtering, despite
every one of those models having a populated organization_id column (set
correctly by incident_builder.py / the log upload endpoints). Any
authenticated user in any tenant could read every other tenant's logs,
incidents, AI analyses, dashboard stats, and knowledge base, and could
generate outbound comms text from another org's incident.

These tests build a second, independent organization + user directly
against the database and confirm org A's data is invisible to org B.
"""
import uuid
from datetime import datetime, timedelta

from app.models import Organization, User, LogEntry, Incident, KnowledgeBaseEntry
from app.security import create_access_token, hash_password


def _make_org_and_user(db_session, org_slug_prefix):
    suffix = uuid.uuid4().hex[:8]
    org = Organization(slug=f"{org_slug_prefix}-{suffix}", name=f"{org_slug_prefix} {suffix}")
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)

    user = User(
        organization_id=org.id,
        username=f"{org_slug_prefix}user{suffix}",
        email=f"{org_slug_prefix}user{suffix}@example.com",
        password_hash=hash_password("TestPass123"),
        display_name=f"{org_slug_prefix}user{suffix}",
        role="user",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    token = create_access_token(subject=user.username, role=user.role)
    headers = {"Authorization": f"Bearer {token}"}
    return org, user, headers


def _make_log_entry(db_session, org_id, service="orga-secret-service", level="FATAL"):
    entry = LogEntry(
        organization_id=org_id, timestamp=datetime.utcnow(), level=level,
        service=service, module="core", message="Fatal: something org-specific broke",
        raw="FATAL core: something org-specific broke",
    )
    db_session.add(entry)
    db_session.commit()
    db_session.refresh(entry)
    return entry


def _make_incident(db_session, org_id, service="orga-secret-service", title="OrgASecretIncident"):
    now = datetime.utcnow()
    inc = Incident(
        organization_id=org_id, title=title, service=service, module="core",
        severity="FATAL", count=3, score=90.0,
        first_seen=now - timedelta(hours=1), last_seen=now,
        sample_raw="FATAL core: something org-specific broke", status="open",
    )
    db_session.add(inc)
    db_session.commit()
    db_session.refresh(inc)
    return inc


def _make_kb_entry(db_session, org_id, title="OrgASecretFix"):
    kb = KnowledgeBaseEntry(
        organization_id=org_id, title=title, service="orga-secret-service", severity="FATAL",
        root_cause="root cause", fix="the fix", recovery_steps=[], eta="10m",
        confidence=0.8, tags=["orga"], resolved_at=datetime.utcnow(),
    )
    db_session.add(kb)
    db_session.commit()
    db_session.refresh(kb)
    return kb


def test_cross_tenant_incident_list_excludes_foreign_org(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga")
    _, _, headers_b = _make_org_and_user(db_session, "logb")
    inc = _make_incident(db_session, org_a.id)

    resp = client.get("/api/incidents/", headers=headers_b)
    assert resp.status_code == 200
    assert inc.id not in [i["id"] for i in resp.json()]


def test_cross_tenant_incident_get_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga2")
    _, _, headers_b = _make_org_and_user(db_session, "logb2")
    inc = _make_incident(db_session, org_a.id)

    resp = client.get(f"/api/incidents/{inc.id}", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_incident_get_ok_for_owning_org(client, db_session):
    org_a, _, headers_a = _make_org_and_user(db_session, "loga3")
    inc = _make_incident(db_session, org_a.id)

    resp = client.get(f"/api/incidents/{inc.id}", headers=headers_a)
    assert resp.status_code == 200


def test_cross_tenant_log_search_excludes_foreign_org(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga4")
    _, _, headers_b = _make_org_and_user(db_session, "logb4")
    entry = _make_log_entry(db_session, org_a.id)

    resp = client.get("/api/logs/", params={"query": "org-specific"}, headers=headers_b)
    assert resp.status_code == 200
    assert entry.id not in [e["id"] for e in resp.json()]


def test_cross_tenant_dashboard_stats_exclude_foreign_org(client, db_session):
    org_a, _, headers_a = _make_org_and_user(db_session, "loga5")
    org_b, _, headers_b = _make_org_and_user(db_session, "logb5")
    _make_log_entry(db_session, org_a.id)
    _make_log_entry(db_session, org_a.id)
    _make_incident(db_session, org_a.id)

    resp_b = client.get("/api/dashboard/stats", headers=headers_b)
    assert resp_b.status_code == 200
    body_b = resp_b.json()
    # org B has no data of its own — org A's logs/incidents must not leak in.
    assert body_b["total_logs"] == 0
    assert body_b["incidents"] == 0

    resp_a = client.get("/api/dashboard/stats", headers=headers_a)
    assert resp_a.status_code == 200
    assert resp_a.json()["total_logs"] >= 2


def test_cross_tenant_analysis_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga6")
    _, _, headers_b = _make_org_and_user(db_session, "logb6")
    inc = _make_incident(db_session, org_a.id)

    resp = client.get(f"/api/incidents/{inc.id}/analysis", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_runbook_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga7")
    _, _, headers_b = _make_org_and_user(db_session, "logb7")
    inc = _make_incident(db_session, org_a.id)

    resp = client.post(f"/api/incidents/{inc.id}/runbook", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_similar_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga8")
    _, _, headers_b = _make_org_and_user(db_session, "logb8")
    inc = _make_incident(db_session, org_a.id)

    resp = client.get(f"/api/incidents/{inc.id}/similar", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_comms_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga9")
    _, _, headers_b = _make_org_and_user(db_session, "logb9")
    inc = _make_incident(db_session, org_a.id)

    resp = client.post(
        f"/api/incidents/{inc.id}/comms", json={"channel": "slack", "enhance": False}, headers=headers_b,
    )
    assert resp.status_code == 404


def test_cross_tenant_reports_exclude_foreign_org(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga10")
    _, _, headers_b = _make_org_and_user(db_session, "logb10")
    inc = _make_incident(db_session, org_a.id, title="TotallyUniqueOrgATitle12345")

    resp = client.get("/api/reports/markdown", headers=headers_b)
    assert resp.status_code == 200
    assert "TotallyUniqueOrgATitle12345" not in resp.text
    assert inc.id not in resp.text


def test_cross_tenant_knowledge_base_list_excludes_foreign_org(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga11")
    _, _, headers_b = _make_org_and_user(db_session, "logb11")
    kb = _make_kb_entry(db_session, org_a.id)

    resp = client.get("/api/knowledge-base/", headers=headers_b)
    assert resp.status_code == 200
    assert kb.id not in [k["id"] for k in resp.json()]


def test_cross_tenant_knowledge_base_compare_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "loga12")
    _, _, headers_b = _make_org_and_user(db_session, "logb12")
    kb1 = _make_kb_entry(db_session, org_a.id, title="A")
    kb2 = _make_kb_entry(db_session, org_a.id, title="B")

    resp = client.get("/api/knowledge-base/compare", params={"ids": f"{kb1.id},{kb2.id}"}, headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_chat_excludes_foreign_org_context(client, db_session, monkeypatch):
    """The AI chat endpoint must never fold another tenant's log/incident
    data into its context or its answer."""
    org_a, _, _ = _make_org_and_user(db_session, "loga13")
    _, _, headers_b = _make_org_and_user(db_session, "logb13")
    _make_log_entry(db_session, org_a.id, service="orga-only-service-xyz")
    _make_incident(db_session, org_a.id, service="orga-only-service-xyz", title="OrgAOnlyIncidentXYZ")

    from app.ai import orchestrator

    captured = {}

    async def _fake_chat(db, message, log_context, incident_summary, recent_logs, incidents, **kwargs):
        captured["log_context"] = log_context
        captured["incident_summary"] = incident_summary
        return "canned reply", "heuristic", "none"

    monkeypatch.setattr(orchestrator, "chat", _fake_chat)

    resp = client.post("/api/chat/", json={"message": "hello"}, headers=headers_b)
    assert resp.status_code == 200
    assert "orga-only-service-xyz" not in captured["log_context"]
    assert "OrgAOnlyIncidentXYZ" not in captured["incident_summary"]
