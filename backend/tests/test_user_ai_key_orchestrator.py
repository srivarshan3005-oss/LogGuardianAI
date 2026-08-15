"""
Tests that a user's personal 'Bring Your Own AI API Key' (see
app/services/user_ai_settings.py) actually reaches the provider through
app/ai/orchestrator.py's existing provider chain, without a second AI
implementation, and never overrides organization governance or other
users' requests. Uses the same httpx-mocking pattern as
tests/test_ai_providers.py.
"""
import uuid

import httpx
import pytest

from app.ai import orchestrator
from app.models import Incident, User
from app.services import user_ai_settings


def _make_user(db_session, test_org):
    username = f"aikeyuser{uuid.uuid4().hex[:8]}"
    user = User(
        organization_id=test_org.id, username=username, email=f"{username}@example.com",
        password_hash="not-a-real-hash",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _make_incident(db_session, test_org):
    incident = Incident(
        organization_id=test_org.id, title="ConnectionRefused", service="payments",
        module="net", severity="CRITICAL", count=2, score=70.0,
        sample_raw="ConnectionRefused: database-primary:5432", status="open",
    )
    db_session.add(incident)
    db_session.commit()
    db_session.refresh(incident)
    return incident


class _FakeResponse:
    def __init__(self, json_data):
        self._json = json_data

    def raise_for_status(self):
        pass

    def json(self):
        return self._json


class _RecordingClient:
    """Records the headers/body of every POST made through it, so tests can
    assert the user's personal key actually reached the outgoing request
    (and, just as importantly, that it's never logged anywhere else)."""
    calls: list[dict] = []

    def __init__(self, response_json):
        self._response_json = response_json

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None, **kw):
        _RecordingClient.calls.append({"url": url, "headers": headers, "json": json})
        return _FakeResponse(self._response_json)


@pytest.fixture(autouse=True)
def _reset_recorded_calls():
    _RecordingClient.calls = []
    yield
    _RecordingClient.calls = []


@pytest.mark.asyncio
async def test_personal_key_is_used_when_configured(db_session, test_org, monkeypatch):
    """No server-managed Claude key configured at all — a request must
    still succeed via AI (not fall through to heuristic) once the user has
    saved their own personal key, and that exact key must be the one sent
    to the provider."""
    monkeypatch.setattr("app.config.settings.anthropic_api_key", "")  # server has no key
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _RecordingClient(
        {"content": [{"type": "text", "text": '{"root_cause": "personal key answered"}'}]}
    ))

    user = _make_user(db_session, test_org)
    personal_key = "sk-ant-api03-this-is-the-users-own-key-0000"
    user_ai_settings.save_key(db_session, user.id, "claude", personal_key)

    incident = _make_incident(db_session, test_org)
    result = await orchestrator.analyze_incident(
        db_session, incident, [], organization_id=test_org.id, actor_user_id=user.id,
    )

    assert result.source == "ai"
    assert result.provider == "claude"
    assert len(_RecordingClient.calls) == 1
    assert _RecordingClient.calls[0]["headers"]["x-api-key"] == personal_key


@pytest.mark.asyncio
async def test_no_personal_key_falls_back_to_server_managed_behavior(db_session, test_org, monkeypatch):
    """A user who never configured a personal key must experience exactly
    today's behavior: with no server key either, straight to heuristic."""
    monkeypatch.setattr("app.config.settings.anthropic_api_key", "")
    monkeypatch.setattr("app.config.settings.openai_api_key", "")
    monkeypatch.setattr("app.config.settings.google_api_key", "")

    user = _make_user(db_session, test_org)
    incident = _make_incident(db_session, test_org)

    result = await orchestrator.analyze_incident(
        db_session, incident, [], organization_id=test_org.id, actor_user_id=user.id,
    )
    assert result.source == "heuristic"
    assert result.provider == "heuristic"
    assert _RecordingClient.calls == []


@pytest.mark.asyncio
async def test_personal_key_failure_falls_back_to_normal_chain(db_session, test_org, monkeypatch):
    """If the user's personal key doesn't work (e.g. revoked), the request
    must still succeed via the normal server-managed fallback chain rather
    than hard-failing the user's request."""
    class _FailingClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("app.config.settings.anthropic_api_key", "")
    monkeypatch.setattr("app.config.settings.openai_api_key", "")
    monkeypatch.setattr("app.config.settings.google_api_key", "")
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FailingClient())

    user = _make_user(db_session, test_org)
    user_ai_settings.save_key(db_session, user.id, "claude", "sk-ant-a-now-revoked-key-0000000")
    incident = _make_incident(db_session, test_org)

    result = await orchestrator.analyze_incident(
        db_session, incident, [], organization_id=test_org.id, actor_user_id=user.id,
    )
    assert result.source == "heuristic"  # graceful fallback, no exception raised


@pytest.mark.asyncio
async def test_personal_key_never_used_when_org_disallows_external_ai(db_session, test_org, monkeypatch):
    """Org governance ('no external AI at all') must not be bypassable via
    a user's own personal key — that boundary matters more than the
    convenience feature."""
    from app.models import Organization

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _RecordingClient(
        {"content": [{"type": "text", "text": '{"root_cause": "should never be reached"}'}]}
    ))

    org = db_session.query(Organization).filter(Organization.id == test_org.id).first()
    org.ai_settings = {**(org.ai_settings or {}), "allow_external_ai": False}
    db_session.add(org)
    db_session.commit()

    user = _make_user(db_session, test_org)
    user_ai_settings.save_key(db_session, user.id, "claude", "sk-ant-should-not-be-used-0000000")
    incident = _make_incident(db_session, test_org)

    result = await orchestrator.analyze_incident(
        db_session, incident, [], organization_id=test_org.id, actor_user_id=user.id,
    )
    assert result.source == "heuristic"
    assert _RecordingClient.calls == []

    # Reset org governance so this test doesn't leak state into others.
    org.ai_settings = {**(org.ai_settings or {}), "allow_external_ai": None}
    db_session.add(org)
    db_session.commit()


@pytest.mark.asyncio
async def test_one_users_personal_key_does_not_affect_another_users_request(db_session, test_org, monkeypatch):
    monkeypatch.setattr("app.config.settings.anthropic_api_key", "")
    monkeypatch.setattr("app.config.settings.openai_api_key", "")
    monkeypatch.setattr("app.config.settings.google_api_key", "")
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _RecordingClient(
        {"content": [{"type": "text", "text": '{"root_cause": "user a answered"}'}]}
    ))

    user_a = _make_user(db_session, test_org)
    user_b = _make_user(db_session, test_org)
    user_ai_settings.save_key(db_session, user_a.id, "claude", "sk-ant-user-a-only-0000000")

    incident = _make_incident(db_session, test_org)

    result_a = await orchestrator.analyze_incident(
        db_session, incident, [], organization_id=test_org.id, actor_user_id=user_a.id,
    )
    assert result_a.source == "ai"
    assert _RecordingClient.calls[-1]["headers"]["x-api-key"] == "sk-ant-user-a-only-0000000"

    result_b = await orchestrator.analyze_incident(
        db_session, incident, [], organization_id=test_org.id, actor_user_id=user_b.id,
    )
    assert result_b.source == "heuristic"  # user B has no personal key and no server key exists
