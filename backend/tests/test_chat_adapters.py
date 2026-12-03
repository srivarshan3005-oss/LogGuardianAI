"""Streaming chat adapters, exercised against mocked HTTP transports (no real network)."""
import json

import httpx
import pytest

from app.ai.chat.providers.anthropic_chat import AnthropicChat
from app.ai.chat.providers.base import (
    extract_error_detail, normalize_alternating, parse_retry_after, translate_httpx_error,
)
from app.ai.chat.providers.gemini_chat import GeminiChat
from app.ai.chat.providers.ollama_chat import OllamaChat
from app.ai.chat.providers.openai_style import OpenAIChat, OpenAICompatibleChat
from app.ai.chat.schema import ChatMessage as M
from app.ai.chat.schema import ProviderError
from app.config import settings

SECRET = "sk-test-SECRETKEY-1234567890abcdef"


def sse(*events, event_names=None):
    out = []
    for i, e in enumerate(events):
        if event_names and event_names[i]:
            out.append(f"event: {event_names[i]}")
        out.append("data: " + (e if isinstance(e, str) else json.dumps(e)))
        out.append("")
    return ("\n".join(out) + "\n").encode()


def make(provider, handler):
    """Attach a MockTransport; returns (provider, captured_requests)."""
    captured = []

    def wrapped(request: httpx.Request):
        captured.append(request)
        return handler(request)

    provider.transport = httpx.MockTransport(wrapped)
    return provider, captured


async def collect(provider, messages=None, **kw):
    kw.setdefault("system", "sys")
    kw.setdefault("model", "m1")
    kw.setdefault("max_tokens", 100)
    kw.setdefault("temperature", None)
    kw.setdefault("api_key", SECRET)
    events = []
    async for ev in provider.stream_chat(messages=messages or [M("user", "hi")], **kw):
        events.append(ev)
    return events


def text_of(events):
    return "".join(e.text for e in events if e.kind == "delta")


# ----------------------------- helpers ---------------------------------------------

def test_parse_retry_after():
    assert parse_retry_after("3") == 3.0
    assert parse_retry_after("2.5") == 2.5
    assert parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT") is None
    assert parse_retry_after(None) is None
    assert parse_retry_after("-4") is None


def test_extract_error_detail_scrubs_secret_and_truncates():
    body = json.dumps({"error": {"message": f"Incorrect API key provided: {SECRET}. " + "x" * 500}})
    detail = extract_error_detail(body, (SECRET,))
    assert SECRET not in detail
    assert len(detail) <= 200
    assert extract_error_detail("not json") == ""
    assert extract_error_detail(json.dumps({"error": "plain string"})) == "plain string"


def test_extract_error_detail_redacts_secret_patterns():
    body = json.dumps({"error": {"message": "bad key AKIAABCDEFGHIJKLMNOP given"}})
    assert "AKIAABCDEFGHIJKLMNOP" not in extract_error_detail(body)


def test_translate_httpx_error_never_leaks_url():
    req = httpx.Request("POST", f"https://secret-host.example/v1?key={SECRET}")
    for exc in (httpx.ConnectError("boom", request=req), httpx.ReadTimeout("t", request=req),
                httpx.RemoteProtocolError("r", request=req), httpx.DecodingError("d", request=req)):
        err = translate_httpx_error("Prov", exc)
        assert SECRET not in err.message and "secret-host" not in err.message
        assert err.retryable is True


def test_normalize_alternating_merges_and_drops_leading_assistant():
    msgs = [M("assistant", "orphan"), M("user", "a"), M("user", "b"), M("assistant", "c"), M("assistant", " "), M("user", "d")]
    out = normalize_alternating(msgs)
    assert [m.role for m in out] == ["user", "assistant", "user"]
    assert out[0].content == "a\n\nb"


# ----------------------------- OpenAI-style ---------------------------------------------

def openai_ok_body():
    return sse(
        {"choices": [{"delta": {"role": "assistant"}}]},
        {"choices": [{"delta": {"content": "Hel"}}]},
        {"choices": [{"delta": {"content": "lo"}, "finish_reason": None}]},
        {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 2}},
        "[DONE]",
    )


async def test_openai_streams_text_and_usage_and_builds_request(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_base", "https://api.openai.test/v1/chat/completions")
    p, cap = make(OpenAIChat(), lambda r: httpx.Response(200, content=openai_ok_body()))
    events = await collect(p, [M("user", "q1"), M("assistant", "a1"), M("user", "q2")], temperature=0.3, max_tokens=55)
    assert text_of(events) == "Hello"
    usage = [e for e in events if e.kind == "usage"][0].usage
    assert (usage.prompt_tokens, usage.completion_tokens) == (7, 2)
    req = cap[0]
    assert str(req.url) == "https://api.openai.test/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {SECRET}"
    body = json.loads(req.content)
    assert body["stream"] is True and body["model"] == "m1" and body["temperature"] == 0.3
    assert body["max_completion_tokens"] == 55 and "max_tokens" not in body
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "user"]
    assert body["messages"][0]["content"] == "sys"


async def test_openai_compatible_uses_max_tokens_and_no_auth_without_key(monkeypatch):
    monkeypatch.setattr(settings, "openai_compatible_base_url", "http://localhost:1234/v1/")
    monkeypatch.setattr(settings, "openai_compatible_api_key", "")
    monkeypatch.setattr(settings, "openai_compatible_model", "local-model")
    p, cap = make(OpenAICompatibleChat(), lambda r: httpx.Response(200, content=openai_ok_body()))
    assert p.is_configured() and p.default_model() == "local-model"
    events = await collect(p, api_key=None)
    assert text_of(events) == "Hello"
    assert str(cap[0].url) == "http://localhost:1234/v1/chat/completions"
    assert "authorization" not in cap[0].headers
    body = json.loads(cap[0].content)
    assert body["max_tokens"] == 100 and "max_completion_tokens" not in body


def test_openai_compatible_kind_follows_local_flag(monkeypatch):
    p = OpenAICompatibleChat()
    monkeypatch.setattr(settings, "openai_compatible_is_local", False)
    assert p.kind == "external"
    monkeypatch.setattr(settings, "openai_compatible_is_local", True)
    assert p.kind == "local"


def test_openai_compatible_not_configured_without_url_and_model(monkeypatch):
    monkeypatch.setattr(settings, "openai_compatible_base_url", "")
    monkeypatch.setattr(settings, "openai_compatible_model", "x")
    assert not OpenAICompatibleChat().is_configured()


async def test_openai_ignores_comments_and_blank_deltas():
    body = b": keep-alive\n\n" + sse({"choices": [{"delta": {"content": None}}]}, {"choices": [{"delta": {"content": "x"}}]}, "[DONE]")
    p, _ = make(OpenAIChat(), lambda r: httpx.Response(200, content=body))
    assert text_of(await collect(p)) == "x"


@pytest.mark.parametrize("status,kind,retryable", [
    (401, "auth", False), (403, "auth", False), (404, "model_not_found", False),
    (429, "rate_limit", True), (500, "unavailable", True), (503, "unavailable", True), (400, "bad_request", False),
])
async def test_openai_http_errors_are_classified_and_safe(status, kind, retryable):
    body = json.dumps({"error": {"message": f"nope {SECRET}"}})
    p, _ = make(OpenAIChat(), lambda r: httpx.Response(status, content=body, headers={"retry-after": "3"}))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    err = ei.value
    assert (err.kind, err.retryable, err.status) == (kind, retryable, status)
    assert SECRET not in err.message
    if status == 429:
        assert err.retry_after == 3.0


async def test_openai_content_filter_and_malformed_and_inband_error():
    p, _ = make(OpenAIChat(), lambda r: httpx.Response(200, content=sse({"choices": [{"delta": {}, "finish_reason": "content_filter"}]})))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "content_filtered"

    p, _ = make(OpenAIChat(), lambda r: httpx.Response(200, content=b"data: {not json\n\n"))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "unknown"

    p, _ = make(OpenAIChat(), lambda r: httpx.Response(200, content=sse({"error": {"message": f"quota {SECRET}"}})))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert SECRET not in ei.value.message


async def test_openai_transport_errors_map_without_leaking():
    def boom(request):
        raise httpx.ConnectError("refused", request=request)
    p, _ = make(OpenAIChat(), boom)
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "unavailable" and ei.value.retryable and SECRET not in ei.value.message

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)
    p, _ = make(OpenAIChat(), slow)
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "timeout"


async def test_openai_list_models_and_health(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", SECRET)
    monkeypatch.setattr(settings, "openai_api_base", "https://api.openai.test/v1/chat/completions")
    p, cap = make(OpenAIChat(), lambda r: httpx.Response(200, json={"data": [{"id": "gpt-a"}, {"id": "gpt-b"}]}))
    models = await p.list_models(None)
    assert [m.id for m in models] == ["gpt-a", "gpt-b"]
    assert str(cap[0].url) == "https://api.openai.test/v1/models"
    h = await p.health(None)
    assert h.reachable is True and h.configured is True and len(h.models) == 2


async def test_health_reports_failure_and_unconfigured(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", SECRET)
    p, _ = make(OpenAIChat(), lambda r: httpx.Response(401, json={"error": {"message": "bad"}}))
    h = await p.health(None)
    assert h.reachable is False and "rejected the API key" in h.detail
    monkeypatch.setattr(settings, "openai_api_key", "")
    h2 = await OpenAIChat().health(None)
    assert h2.configured is False and h2.reachable is None


# ----------------------------- Anthropic ------------------------------------------------

def anthropic_ok_body():
    return sse(
        {"type": "message_start", "message": {"usage": {"input_tokens": 11}}},
        {"type": "content_block_start", "index": 0},
        {"type": "ping"},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi "}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "there"}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 4}},
        {"type": "message_stop"},
        event_names=["message_start", "content_block_start", "ping", "content_block_delta", "content_block_delta", "message_delta", "message_stop"],
    )


async def test_anthropic_streams_and_builds_request(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_base", "https://api.anthropic.test/v1/messages")
    p, cap = make(AnthropicChat(), lambda r: httpx.Response(200, content=anthropic_ok_body()))
    events = await collect(p, [M("assistant", "orphan"), M("user", "a"), M("user", "b")], temperature=0.2)
    assert text_of(events) == "Hi there"
    u = [e for e in events if e.kind == "usage"][0].usage
    assert (u.prompt_tokens, u.completion_tokens) == (11, 4)
    req = cap[0]
    assert req.headers["x-api-key"] == SECRET and "anthropic-version" in req.headers
    body = json.loads(req.content)
    assert body["system"] == "sys" and body["stream"] is True and body["max_tokens"] == 100 and body["temperature"] == 0.2
    assert body["messages"] == [{"role": "user", "content": "a\n\nb"}]


async def test_anthropic_error_events_and_http_errors():
    err_body = sse({"type": "error", "error": {"type": "overloaded_error", "message": "x"}}, event_names=["error"])
    p, _ = make(AnthropicChat(), lambda r: httpx.Response(200, content=err_body))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "unavailable" and ei.value.retryable

    rl = sse({"type": "error", "error": {"type": "rate_limit_error"}}, event_names=["error"])
    p, _ = make(AnthropicChat(), lambda r: httpx.Response(200, content=rl))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "rate_limit"

    p, _ = make(AnthropicChat(), lambda r: httpx.Response(401, json={"error": {"message": "invalid x-api-key"}}))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "auth" and SECRET not in ei.value.message


async def test_anthropic_refusal_and_empty_conversation():
    body = sse({"type": "message_delta", "delta": {"stop_reason": "refusal"}, "usage": {"output_tokens": 1}}, event_names=["message_delta"])
    p, _ = make(AnthropicChat(), lambda r: httpx.Response(200, content=body))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "content_filtered"
    with pytest.raises(ProviderError) as ei:
        await collect(p, [M("assistant", "only assistant")])
    assert ei.value.kind == "bad_request"


async def test_anthropic_list_models(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_base", "https://api.anthropic.test/v1/messages")
    p, cap = make(AnthropicChat(), lambda r: httpx.Response(200, json={"data": [{"id": "claude-x", "display_name": "Claude X"}]}))
    models = await p.list_models(SECRET)
    assert models[0].id == "claude-x" and models[0].label == "Claude X"
    assert str(cap[0].url) == "https://api.anthropic.test/v1/models"


# ----------------------------- Gemini ---------------------------------------------------

async def test_gemini_key_in_header_not_url_and_streams(monkeypatch):
    monkeypatch.setattr(settings, "google_api_base", "https://gem.test/v1beta/models")
    body = sse(
        {"candidates": [{"content": {"parts": [{"text": "Bon"}]}}]},
        {"candidates": [{"content": {"parts": [{"text": "jour"}]}, "finishReason": "STOP"}],
         "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2}},
    )
    p, cap = make(GeminiChat(), lambda r: httpx.Response(200, content=body))
    events = await collect(p, [M("user", "a"), M("assistant", "b"), M("user", "c")], model="gemini-x", temperature=0.5)
    assert text_of(events) == "Bonjour"
    req = cap[0]
    assert SECRET not in str(req.url) and req.headers["x-goog-api-key"] == SECRET
    assert str(req.url) == "https://gem.test/v1beta/models/gemini-x:streamGenerateContent?alt=sse"
    payload = json.loads(req.content)
    assert [c["role"] for c in payload["contents"]] == ["user", "model", "user"]
    assert payload["systemInstruction"]["parts"][0]["text"] == "sys"
    assert payload["generationConfig"] == {"maxOutputTokens": 100, "temperature": 0.5}
    u = [e for e in events if e.kind == "usage"][0].usage
    assert (u.prompt_tokens, u.completion_tokens) == (5, 2)


async def test_gemini_safety_blocks_and_http_error():
    p, _ = make(GeminiChat(), lambda r: httpx.Response(200, content=sse({"promptFeedback": {"blockReason": "SAFETY"}})))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "content_filtered"

    p, _ = make(GeminiChat(), lambda r: httpx.Response(200, content=sse({"candidates": [{"finishReason": "SAFETY"}]})))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "content_filtered"

    p, _ = make(GeminiChat(), lambda r: httpx.Response(429, json={"error": {"message": "quota"}}, headers={"retry-after": "30"}))
    with pytest.raises(ProviderError) as ei:
        await collect(p)
    assert ei.value.kind == "rate_limit" and ei.value.retry_after == 30.0


async def test_gemini_list_models_filters_generate_content(monkeypatch):
    monkeypatch.setattr(settings, "google_api_base", "https://gem.test/v1beta/models")
    data = {"models": [
        {"name": "models/g-1", "displayName": "G1", "supportedGenerationMethods": ["generateContent"], "inputTokenLimit": 1000},
        {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]},
    ]}
    p, cap = make(GeminiChat(), lambda r: httpx.Response(200, json=data))
    models = await p.list_models(SECRET)
    assert [m.id for m in models] == ["g-1"] and models[0].context_window == 1000
    assert SECRET not in str(cap[0].url)


# ----------------------------- Ollama ----------------------------------------------------

def ndjson(*objs):
    return ("\n".join(json.dumps(o) for o in objs) + "\n").encode()


async def test_ollama_streams_ndjson_and_usage(monkeypatch):
    monkeypatch.setattr(settings, "ollama_base_url", "http://ollama.test:11434/")
    body = ndjson({"message": {"role": "assistant", "content": "Lo"}, "done": False},
                  {"message": {"content": "cal"}, "done": False},
                  {"message": {"content": ""}, "done": True, "prompt_eval_count": 9, "eval_count": 3})
    p, cap = make(OllamaChat(), lambda r: httpx.Response(200, content=body))
    events = await collect(p, api_key=None, temperature=0.1, max_tokens=77)
    assert text_of(events) == "Local"
    u = [e for e in events if e.kind == "usage"][0].usage
    assert (u.prompt_tokens, u.completion_tokens) == (9, 3)
    req = cap[0]
    assert str(req.url) == "http://ollama.test:11434/api/chat" and "authorization" not in req.headers
    b = json.loads(req.content)
    assert b["stream"] is True and b["options"] == {"num_predict": 77, "temperature": 0.1}
    assert b["messages"][0] == {"role": "system", "content": "sys"}


async def test_ollama_model_missing_and_connect_error_messages():
    p, _ = make(OllamaChat(), lambda r: httpx.Response(404, json={"error": "model 'zzz' not found"}))
    with pytest.raises(ProviderError) as ei:
        await collect(p, model="zzz", api_key=None)
    assert ei.value.kind == "model_not_found" and "ollama pull zzz" in ei.value.message

    def refuse(request):
        raise httpx.ConnectError("refused", request=request)
    p, _ = make(OllamaChat(), refuse)
    with pytest.raises(ProviderError) as ei:
        await collect(p, api_key=None)
    assert ei.value.kind == "unavailable" and "Is it running" in ei.value.message
    assert "11434" not in ei.value.message   # internal address is not echoed to end users


async def test_ollama_inband_error_and_list_models():
    p, _ = make(OllamaChat(), lambda r: httpx.Response(200, content=ndjson({"error": "model not found"})))
    with pytest.raises(ProviderError) as ei:
        await collect(p, api_key=None)
    assert ei.value.kind == "model_not_found"

    tags = {"models": [{"name": "llama3.2:latest", "details": {"parameter_size": "3.2B"}}, {"name": "qwen2.5:7b"}]}
    p, _ = make(OllamaChat(), lambda r: httpx.Response(200, json=tags))
    models = await p.list_models(None)
    assert [m.id for m in models] == ["llama3.2:latest", "qwen2.5:7b"]
    assert "3.2B" in models[0].label


def test_ollama_configured_only_when_enabled(monkeypatch):
    monkeypatch.setattr(settings, "ollama_enabled", False)
    assert not OllamaChat().is_configured()
    monkeypatch.setattr(settings, "ollama_enabled", True)
    assert OllamaChat().is_configured()
    assert OllamaChat().kind == "local"
