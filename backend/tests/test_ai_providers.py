"""Provider adapter tests — each adapter tested for is_configured() gating
and graceful None-on-failure behavior, with HTTP calls mocked (no real
network access to AI vendors in tests)."""
import pytest

from app.ai.contracts import AIRequestContext
from app.ai.providers.claude_provider import ClaudeProvider
from app.ai.providers.gemini_provider import GeminiProvider
from app.ai.providers.heuristic_provider import HeuristicProvider
from app.ai.providers.openai_provider import OpenAIProvider


class DummyIncident:
    id = "INC-test1"
    service = "test-service"
    severity = "FATAL"
    count = 3
    sample_raw = "OutOfMemoryError: heap exceeded"
    title = "OutOfMemoryError"


@pytest.mark.asyncio
async def test_claude_provider_not_configured_returns_none(monkeypatch):
    monkeypatch.setattr("app.config.settings.anthropic_api_key", "")
    provider = ClaudeProvider()
    assert provider.is_configured() is False
    result = await provider.complete(system="sys", prompt="hello")
    assert result is None


@pytest.mark.asyncio
async def test_openai_provider_not_configured_returns_none(monkeypatch):
    monkeypatch.setattr("app.config.settings.openai_api_key", "")
    provider = OpenAIProvider()
    assert provider.is_configured() is False
    assert await provider.complete(system="sys", prompt="hello") is None


@pytest.mark.asyncio
async def test_gemini_provider_not_configured_returns_none(monkeypatch):
    monkeypatch.setattr("app.config.settings.google_api_key", "")
    provider = GeminiProvider()
    assert provider.is_configured() is False
    assert await provider.complete(system="sys", prompt="hello") is None


@pytest.mark.asyncio
async def test_provider_adapter_swallows_http_errors(monkeypatch):
    """An adapter must never raise on a real HTTP-layer failure — the
    orchestrator's fallback chain depends on this to move to the next
    provider rather than crashing the request."""
    monkeypatch.setattr("app.config.settings.anthropic_api_key", "fake-key-for-test")
    provider = ClaudeProvider()
    assert provider.is_configured() is True

    import httpx

    class FailingClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            raise httpx.ConnectError("simulated network failure")

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: FailingClient())

    result = await provider.complete(system="sys", prompt="hello")
    assert result is None  # caught internally, not propagated


@pytest.mark.asyncio
async def test_heuristic_provider_always_configured():
    provider = HeuristicProvider()
    assert provider.is_configured() is True


class _FakeResponse:
    def __init__(self, json_data):
        self._json = json_data

    def raise_for_status(self):
        pass

    def json(self):
        return self._json


class _FakeClient:
    def __init__(self, response_json):
        self._response_json = response_json

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, *a, **kw):
        return _FakeResponse(self._response_json)


@pytest.mark.asyncio
async def test_claude_provider_parses_successful_response(monkeypatch):
    """Verifies the success path, not just failure handling — a bug in this
    parsing logic would otherwise go undetected by the test suite."""
    monkeypatch.setattr("app.config.settings.anthropic_api_key", "fake-key")
    provider = ClaudeProvider()

    import httpx
    fake_body = {"content": [{"type": "text", "text": '{"root_cause": "test"}'}]}
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient(fake_body))

    result = await provider.complete(system="sys", prompt="hello")
    assert result == '{"root_cause": "test"}'


@pytest.mark.asyncio
async def test_openai_provider_parses_successful_response(monkeypatch):
    monkeypatch.setattr("app.config.settings.openai_api_key", "fake-key")
    provider = OpenAIProvider()

    import httpx
    fake_body = {"choices": [{"message": {"content": '{"root_cause": "openai-test"}'}}]}
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient(fake_body))

    result = await provider.complete(system="sys", prompt="hello")
    assert result == '{"root_cause": "openai-test"}'


@pytest.mark.asyncio
async def test_openai_provider_handles_empty_choices(monkeypatch):
    monkeypatch.setattr("app.config.settings.openai_api_key", "fake-key")
    provider = OpenAIProvider()

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient({"choices": []}))

    assert await provider.complete(system="sys", prompt="hello") is None


@pytest.mark.asyncio
async def test_gemini_provider_parses_successful_response(monkeypatch):
    monkeypatch.setattr("app.config.settings.google_api_key", "fake-key")
    provider = GeminiProvider()

    import httpx
    fake_body = {"candidates": [{"content": {"parts": [{"text": '{"root_cause": "gemini-test"}'}]}}]}
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient(fake_body))

    result = await provider.complete(system="sys", prompt="hello")
    assert result == '{"root_cause": "gemini-test"}'


@pytest.mark.asyncio
async def test_gemini_provider_handles_empty_candidates(monkeypatch):
    monkeypatch.setattr("app.config.settings.google_api_key", "fake-key")
    provider = GeminiProvider()

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient({"candidates": []}))

    assert await provider.complete(system="sys", prompt="hello") is None


@pytest.mark.asyncio
async def test_heuristic_provider_analyze_incident():
    provider = HeuristicProvider()
    context = AIRequestContext(task="analyze_incident", incident_id="INC-test1",
                                extra={"incident": DummyIncident(), "related_services": []})
    result = await provider.complete(system="sys", prompt="ignored", context=context)
    assert result is not None
    import json
    parsed = json.loads(result)
    assert "root_cause" in parsed
    assert "confidence" in parsed


@pytest.mark.asyncio
async def test_heuristic_provider_comms_returns_none():
    """No deterministic equivalent exists for comms enhancement — documented
    behavior, not a bug."""
    provider = HeuristicProvider()
    context = AIRequestContext(task="comms", extra={"template": "x", "channel": "slack"})
    result = await provider.complete(system="sys", prompt="ignored", context=context)
    assert result is None
