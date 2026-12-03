"""
Phase 7 — AI / Multi-Agent reliability audit regression tests.

Critical finding: GeminiProvider passes its API key as a URL query
parameter (Google's Generative Language API requires this — it's not a
choice made in this codebase). httpx.HTTPStatusError's string
representation includes the full request URL — confirmed empirically:
str(exc) for a 403 response literally reads
".../generateContent?key=<the actual key>". Before this fix, no provider
logged anything on failure at all (a real observability gap in its own
right); the fix adds logging via a shared helper that only ever emits the
exception's class name and HTTP status code, never str(exc) or the
exception object — verified below by actually triggering a
Gemini HTTPStatusError against a real (mocked-response) httpx transport and
asserting the key never appears in anything captured by caplog.
"""
import logging

import httpx
import pytest

from app.ai.contracts import AIRequestContext
from app.ai.providers.base import log_provider_error
from app.ai.providers.claude_provider import ClaudeProvider
from app.ai.providers.gemini_provider import GeminiProvider


# ---------------------------------------------------------------------------
# The critical secret-leak-prevention finding
# ---------------------------------------------------------------------------

async def test_gemini_provider_failure_never_logs_the_api_key(monkeypatch, caplog):
    secret_key = "AIzaSyREALLYSECRETTESTKEY0000000000"
    monkeypatch.setattr("app.config.settings.google_api_key", secret_key)
    provider = GeminiProvider()
    assert provider.is_configured() is True

    class _FakeResponse:
        status_code = 403
        request = httpx.Request("POST", f"https://example.invalid/v1/models/x:generateContent?key={secret_key}")

        def raise_for_status(self):
            raise httpx.HTTPStatusError(
                f"Client error '403 Forbidden' for url "
                f"'https://example.invalid/v1/models/x:generateContent?key={secret_key}'",
                request=self.request, response=self,
            )

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kwargs):
            # Sanity checks: the adapter must authenticate via the x-goog-api-key
            # header and must NEVER put the key in the URL (URLs end up in
            # exception text, proxy logs and tracebacks). Asserting the header
            # carries the key keeps this test from passing for the wrong reason.
            assert secret_key not in url
            assert kwargs["headers"]["x-goog-api-key"] == secret_key
            return _FakeResponse()

    monkeypatch.setattr("app.ai.providers.gemini_provider.httpx.AsyncClient", lambda **kw: _FakeClient())

    with caplog.at_level(logging.WARNING, logger="logguardian.ai"):
        result = await provider.complete(system="sys", prompt="hello")

    assert result is None
    all_log_text = "\n".join(f"{r.message}" for r in caplog.records)
    assert secret_key not in all_log_text
    # But it must not be silent either — a failure should still be observable.
    assert any("gemini" in r.message.lower() for r in caplog.records)
    assert any("HTTPStatusError" in r.message for r in caplog.records)
    assert any("403" in r.message for r in caplog.records)


def test_log_provider_error_never_logs_str_of_exception(caplog):
    """Direct unit test of the shared helper's contract: it must format its
    own message from type(exc).__name__ / status code only, never include
    str(exc) anywhere — this is what every provider and the orchestrator's
    adapter-contract-violation catch sites rely on."""
    secret_bearing_message = "super secret token abc123 must never appear in logs"
    exc = ValueError(secret_bearing_message)

    with caplog.at_level(logging.WARNING, logger="logguardian.ai"):
        log_provider_error("testprovider", exc)

    all_log_text = "\n".join(r.message for r in caplog.records)
    assert secret_bearing_message not in all_log_text
    assert "ValueError" in all_log_text


async def test_orchestrator_adapter_contract_violation_path_never_logs_secret(monkeypatch, caplog):
    """If a provider adapter ever violated its 'never raise' contract (a
    bug), the orchestrator's outer safety-net catch must still never leak a
    secret via logger.exception()'s traceback rendering."""
    from app.ai import orchestrator

    secret_key = "sk-outer-catch-secret-999"

    class _BuggyProvider:
        name = "buggyprovider"

        def is_configured(self):
            return True

        async def complete(self, **kwargs):
            # Simulates an adapter bug: raising instead of catching its own
            # HTTP error internally, with the secret embedded the same way
            # Gemini's real URL-based auth would produce it.
            raise RuntimeError(f"unexpected failure calling https://api.example/x?key={secret_key}")

    monkeypatch.setattr(orchestrator, "get_provider", lambda name: _BuggyProvider())

    with caplog.at_level(logging.WARNING, logger="logguardian.ai"):
        raw_text, provider_name = await orchestrator._run_provider_chain(
            order=["buggyprovider", "heuristic"], system="sys", prompt="hello",
            max_tokens=100, context=AIRequestContext(task="chat"),
        )

    all_log_text = "\n".join(r.message for r in caplog.records)
    assert secret_key not in all_log_text
    assert any("RuntimeError" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# Provider failures are now observable (previously: zero logging at all)
# ---------------------------------------------------------------------------

async def test_claude_provider_failure_is_logged(monkeypatch, caplog):
    monkeypatch.setattr("app.config.settings.anthropic_api_key", "fake-key")
    provider = ClaudeProvider()

    class _FailingClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            raise httpx.ConnectError("simulated network failure")

    monkeypatch.setattr("app.ai.providers.claude_provider.httpx.AsyncClient", lambda **kw: _FailingClient())

    with caplog.at_level(logging.WARNING, logger="logguardian.ai"):
        result = await provider.complete(system="sys", prompt="hello")

    assert result is None
    assert any("claude" in r.message.lower() and "ConnectError" in r.message for r in caplog.records)
