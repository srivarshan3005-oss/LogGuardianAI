"""LIVE Ollama integration tests.

These talk to a REAL Ollama server. They are skipped unless both are set:

    LG_LIVE_OLLAMA_URL    e.g. http://127.0.0.1:11434
    LG_LIVE_OLLAMA_MODEL  a model that server already has (e.g. llama3.2:latest)

What they prove: our adapter, the SSE endpoint, persistence and error mapping work against the
genuine Ollama wire protocol (NDJSON streaming, /api/tags, 404 for a missing model, connection
refusal). What they do NOT prove: answer quality. If the model is a random-weight protocol-test
model (scripts/make_tiny_ollama_model.py) the text is gibberish by design, so no assertion here
looks at the *content* of an answer, only its shape.
"""
from __future__ import annotations

import asyncio
import json
import os
import uuid

import pytest

from app.ai.chat.registry import CHAT_PROVIDERS
from app.ai.chat.schema import ChatMessage as M
from app.ai.chat.schema import ProviderError
from app.config import settings

URL = os.environ.get("LG_LIVE_OLLAMA_URL")
MODEL = os.environ.get("LG_LIVE_OLLAMA_MODEL")

pytestmark = pytest.mark.skipif(not (URL and MODEL), reason="LG_LIVE_OLLAMA_URL / LG_LIVE_OLLAMA_MODEL not set")


@pytest.fixture()
def live_ollama(monkeypatch):
    monkeypatch.setattr(settings, "ollama_enabled", True)
    monkeypatch.setattr(settings, "ollama_base_url", URL)
    monkeypatch.setattr(settings, "ollama_model", MODEL)
    monkeypatch.setattr(settings, "ai_chat_provider_order", ["ollama"])
    return CHAT_PROVIDERS["ollama"]


def _parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            events.append((name, data))
    return events


@pytest.fixture()
def headers(client):
    from app.rate_limit import limiter
    limiter.reset()
    u = f"live{uuid.uuid4().hex[:8]}"
    r = client.post("/api/auth/register", json={"username": u, "email": f"{u}@example.com", "password": "TestPass123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _collect(provider, model, prompt="hello", max_tokens=12):
    events = []
    async for ev in provider.stream_chat(messages=[M("user", prompt)], system="You are a test.", model=model,
                                         max_tokens=max_tokens, temperature=0, api_key=None):
        events.append(ev)
    return events


def test_adapter_streams_many_incremental_deltas_then_usage(live_ollama):
    events = asyncio.run(_collect(live_ollama, MODEL))
    deltas = [e for e in events if e.kind == "delta"]
    assert len(deltas) >= 2, "a real stream must arrive as several incremental chunks, not one blob"
    usage = [e for e in events if e.kind == "usage"]
    assert len(usage) == 1 and usage[0].usage.completion_tokens and usage[0].usage.completion_tokens > 0
    assert events.index(usage[0]) == len(events) - 1


def test_adapter_lists_the_real_models_and_includes_ours(live_ollama):
    models = asyncio.run(live_ollama.list_models(None))
    ids = {m.id for m in models}
    assert MODEL in ids or f"{MODEL}:latest" in ids


def test_missing_model_maps_to_model_not_found_with_install_hint(live_ollama):
    with pytest.raises(ProviderError) as ei:
        asyncio.run(_collect(live_ollama, "definitely-not-installed-xyz"))
    assert ei.value.kind == "model_not_found"
    assert "ollama pull" in str(ei.value)


def test_unreachable_server_is_unavailable_not_a_crash(live_ollama, monkeypatch):
    monkeypatch.setattr(settings, "ollama_base_url", "http://127.0.0.1:9")  # discard port: refused
    with pytest.raises(ProviderError) as ei:
        asyncio.run(_collect(live_ollama, MODEL))
    assert ei.value.kind == "unavailable"


def test_consumer_can_stop_midstream_and_server_stays_usable(live_ollama):
    async def go():
        got = 0
        agen = live_ollama.stream_chat(messages=[M("user", "hi")], system="s", model=MODEL, max_tokens=64,
                                       temperature=0, api_key=None)
        async for ev in agen:
            if ev.kind == "delta":
                got += 1
                if got == 2:
                    break
        await agen.aclose()
        return got, await _collect(live_ollama, MODEL)
    got, after = asyncio.run(go())
    assert got == 2 and any(e.kind == "delta" for e in after)


def test_end_to_end_sse_through_the_api_persists_the_assistant_message(client, headers, live_ollama, monkeypatch):
    monkeypatch.setattr(settings, "chat_max_output_tokens", 10)   # bounded: a random-weight model never emits EOS
    conv = client.post("/api/conversations", headers=headers, json={}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", headers=headers,
                    json={"content": "Say something short."})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse(r.text)
    names = [n for n, _ in events]
    assert names[0] == "meta" and "provider" in names and names.count("delta") >= 2 and names[-1] == "done"
    prov = next(d for n, d in events if n == "provider")
    assert prov["provider"] == "ollama"
    streamed = "".join(d["text"] for n, d in events if n == "delta")
    saved = client.get(f"/api/conversations/{conv['id']}", headers=headers).json()["messages"]
    assert [m["role"] for m in saved] == ["user", "assistant"]
    assert saved[1]["content"] == streamed and saved[1]["status"] == "complete"


def test_api_reports_missing_model_as_a_safe_error_event(client, headers, live_ollama, monkeypatch):
    monkeypatch.setattr(settings, "ollama_model", "definitely-not-installed-xyz")
    conv = client.post("/api/conversations", headers=headers, json={}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", headers=headers, json={"content": "hi"})
    events = _parse_sse(r.text)
    err = [d for n, d in events if n == "error"]
    assert err and err[-1]["kind"] == "model_not_found"
    assert "traceback" not in json.dumps(err[-1]).lower()


def test_provider_side_abort_midstream_keeps_the_partial_and_reports_a_safe_error(client, headers, live_ollama, monkeypatch):
    """Real-server behaviour: with a random-weight model Ollama itself aborts a degenerate, repeating
    generation ("token repeat limit reached"). The product must keep what streamed, mark the message
    as an error, and surface a sanitised error event. (With a real model this path is rare, so it is
    only asserted when Ollama actually aborts; otherwise the run must complete cleanly.)"""
    monkeypatch.setattr(settings, "chat_max_output_tokens", 4096)
    conv = client.post("/api/conversations", headers=headers, json={}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", headers=headers, json={"content": "go"})
    events = _parse_sse(r.text)
    last_name, last = events[-1]
    saved = client.get(f"/api/conversations/{conv['id']}", headers=headers).json()["messages"][-1]
    streamed = "".join(d["text"] for n, d in events if n == "delta")
    if last_name == "error":
        assert last["partial"] is True and saved["status"] == "error" and saved["content"] == streamed
        assert "Ollama reported an error" in last["message"]
    else:
        assert last_name == "done" and saved["status"] == "complete"


def test_live_data_interpretation_uses_the_real_model_and_keeps_numbers_deterministic(client, headers, live_ollama, monkeypatch):
    """Real Ollama behind /data-analysis/interpret. Shape only: a random-weight model's text has no meaning."""
    monkeypatch.setattr(settings, "chat_max_output_tokens", 40)
    csv = b"x,y\n1,2\n2,4\n3,6\n4,8\n"
    from app.rate_limit import limiter
    limiter.reset()
    r = client.post("/api/v1/data-analysis/interpret", headers=headers, files={"file": ("t.csv", csv, "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    base = client.post("/api/v1/data-analysis/analyze", headers=headers, files={"file": ("t.csv", csv, "text/csv")}).json()
    assert body["analysis"] == base and base["correlations"][0]["pearson_r"] == 1.0
    i = body["interpretation"]
    assert i["available"] is True and i["provider"] == "ollama" and i["external"] is False
    assert i["sent_raw_rows"] is False and set(i["grounding"]) == {"figures_checked", "unverified_figures", "all_figures_traceable"}


def test_live_website_draft_real_model_output_is_gated_by_spec_validation(client, headers, live_ollama, monkeypatch):
    """A random-weight model cannot produce a valid site spec. The point: real model text goes through the real
    pipeline and is REJECTED by validation instead of being built. (Real-model draft QUALITY is not tested here.)"""
    monkeypatch.setattr(settings, "chat_max_output_tokens", 60)
    from app.rate_limit import limiter
    limiter.reset()
    r = client.post("/api/v1/website-builder/draft", headers=headers, json={"prompt": "A small bakery website"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["available"] is True and j["provider"] == "ollama" and j["attempts"] == 2
    assert j["valid"] is False and "spec" not in j and j["errors"]
