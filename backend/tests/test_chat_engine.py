"""Retry / backoff / fallback engine and context trimming."""
import pytest

from app.ai.chat.context import MessageTooLongError, estimate_tokens, trim_history
from app.ai.chat.engine import AllProvidersFailed, Attempt, backoff_delay, stream_with_fallback
from app.ai.chat.prompts import build_system_prompt
from app.ai.chat.schema import ChatMessage as M
from app.ai.chat.schema import Notice, ProviderError, ProviderSelected
from app.config import settings
from tests.chat_fakes import FakeProvider, fatal, retryable


def att(p, model=None):
    return Attempt(p, model or p.default_model(), None, (M("user", "hi"),))


async def run(attempts, sleeps=None):
    sleeps = sleeps if sleeps is not None else []

    async def fake_sleep(s):
        sleeps.append(s)

    out = []
    async for ev in stream_with_fallback(attempts, system="s", max_tokens=10, sleep=fake_sleep):
        out.append(ev)
    return out, sleeps


def deltas(events):
    return "".join(e.text for e in events if getattr(e, "kind", "") == "delta")


@pytest.fixture(autouse=True)
def _retry_settings(monkeypatch):
    monkeypatch.setattr(settings, "chat_max_retries", 2)
    monkeypatch.setattr(settings, "chat_retry_after_cap_seconds", 8.0)


async def test_success_emits_selection_then_text():
    p = FakeProvider(scripts=[["a", "b", ("usage", 1, 2)]])
    events, sleeps = await run([att(p)])
    assert isinstance(events[0], ProviderSelected) and events[0].provider == "fake"
    assert deltas(events) == "ab" and sleeps == []


async def test_retries_retryable_error_with_backoff_then_succeeds():
    p = FakeProvider(scripts=[[retryable()], [retryable()], ["ok"]])
    events, sleeps = await run([att(p)])
    assert deltas(events) == "ok"
    assert sleeps == [0.5, 1.0]
    assert sum(isinstance(e, Notice) for e in events) == 2
    assert len(p.calls) == 3


async def test_retry_after_is_honoured_and_capped():
    assert backoff_delay(0, 3.0) == 3.0
    assert backoff_delay(0, 999) == 8.0
    assert backoff_delay(5, None) == 8.0
    p = FakeProvider(scripts=[[retryable("rate_limit", retry_after=2.0)], ["ok"]])
    _, sleeps = await run([att(p)])
    assert sleeps == [2.0]


async def test_long_retry_after_skips_retries_and_falls_back():
    a = FakeProvider("a", scripts=[[retryable("rate_limit", retry_after=300)]])
    b = FakeProvider("b", scripts=[["from b"]])
    events, sleeps = await run([att(a), att(b)])
    assert deltas(events) == "from b" and sleeps == [] and len(a.calls) == 1
    assert [e.provider for e in events if isinstance(e, ProviderSelected)] == ["a", "b"]


async def test_non_retryable_error_falls_back_immediately():
    a = FakeProvider("a", scripts=[[fatal("auth")]])
    b = FakeProvider("b", scripts=[["fine"]])
    events, sleeps = await run([att(a), att(b)])
    assert deltas(events) == "fine" and sleeps == [] and len(a.calls) == 1
    assert any(isinstance(e, Notice) and "trying" in e.text for e in events)


async def test_retries_exhausted_then_next_provider():
    a = FakeProvider("a", scripts=[[retryable()]])
    b = FakeProvider("b", scripts=[["b ok"]])
    events, sleeps = await run([att(a), att(b)])
    assert len(a.calls) == 3 and deltas(events) == "b ok" and len(sleeps) == 2


async def test_all_fail_raises_combined_error():
    a = FakeProvider("a", scripts=[[fatal("auth")]])
    b = FakeProvider("b", scripts=[[fatal("model_not_found")]])
    with pytest.raises(AllProvidersFailed) as ei:
        await run([att(a), att(b)])
    assert "[Fake a]" in ei.value.message and "[Fake b]" in ei.value.message
    assert ei.value.kind == "model_not_found" and len(ei.value.errors) == 2


async def test_single_provider_failure_keeps_original_message():
    a = FakeProvider("a", scripts=[[fatal("auth")]])
    with pytest.raises(AllProvidersFailed) as ei:
        await run([att(a)])
    assert ei.value.message == "auth problem"


async def test_mid_stream_failure_is_not_retried_or_failed_over():
    a = FakeProvider("a", scripts=[["partial ", retryable()]])
    b = FakeProvider("b", scripts=[["never"]])
    got = []
    with pytest.raises(ProviderError) as ei:
        async for ev in stream_with_fallback([att(a), att(b)], system="s", max_tokens=1):
            got.append(ev)
    assert ei.value.after_output is True and deltas(got) == "partial "
    assert len(a.calls) == 1 and b.calls == []


async def test_no_attempts_is_not_configured():
    with pytest.raises(ProviderError) as ei:
        await run([])
    assert ei.value.kind == "not_configured"


async def test_attempt_messages_and_key_passed_through():
    p = FakeProvider()
    a = Attempt(p, "custom-model", "user-key", (M("user", "x"),))
    await run([a])
    assert p.calls[0]["model"] == "custom-model" and p.calls[0]["api_key"] == "user-key"
    assert p.calls[0]["messages"] == [M("user", "x")] and p.calls[0]["system"] == "s"


# ----------------------------- context trimming -----------------------------------------

def test_estimate_tokens_is_chars_over_four_rounded_up():
    assert estimate_tokens("") == 1 and estimate_tokens("abcd") == 1 and estimate_tokens("abcde") == 2


def test_trim_keeps_everything_when_it_fits():
    msgs = [M("user", "hi"), M("assistant", "yo"), M("user", "q")]
    kept, dropped = trim_history(msgs, 1000)
    assert kept == msgs and dropped == 0


def test_trim_drops_oldest_and_starts_with_user():
    msgs = [M("user", "a" * 400), M("assistant", "b" * 400), M("user", "c" * 400), M("assistant", "d" * 40), M("user", "e" * 40)]
    kept, dropped = trim_history(msgs, 130)
    assert [m.content[0] for m in kept] == ["c", "d", "e"] and dropped == 2
    # budget that would leave an assistant first -> that assistant is dropped too
    msgs2 = [M("user", "a" * 400), M("assistant", "b" * 40), M("user", "c" * 40)]
    kept2, dropped2 = trim_history(msgs2, 25)
    assert kept2[0].role == "user" and kept2[-1].content == "c" * 40 and dropped2 == 2


def test_trim_rejects_oversized_latest_message_and_handles_empty():
    with pytest.raises(MessageTooLongError):
        trim_history([M("user", "x" * 4000)], 100)
    assert trim_history([], 100) == ([], 0)


def test_system_prompt_is_honest_about_capabilities_and_dated():
    from datetime import datetime, timezone
    prompt = build_system_prompt(datetime(2026, 11, 25, tzinfo=timezone.utc))
    assert "2026-11-25" in prompt
    assert "cannot browse the web" in prompt and "Never claim" in prompt
