"""Retry, backoff and provider fallback around the streaming adapters.

Rules:
  * Retries and fallback happen ONLY before the first text token. Once text has
    reached the user it cannot be un-sent or spliced with another model's
    output, so a mid-stream failure is surfaced (ProviderError.after_output).
  * Only retryable errors (429 with a short Retry-After, 5xx, timeouts, dropped
    connections) are retried on the same provider, with capped exponential backoff.
  * Any other failure (bad key, unknown model, ...) moves to the next attempt.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

from app.ai.chat.providers.base import ChatProvider
from app.ai.chat.schema import ChatMessage, Notice, ProviderError, ProviderSelected, StreamEvent
from app.config import settings

logger = logging.getLogger("logguardian.ai.chat")

Sleep = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class Attempt:
    provider: ChatProvider
    model: str
    api_key: str | None = None
    # The messages to send to THIS provider (external providers receive a redacted copy).
    messages: tuple[ChatMessage, ...] = ()


class AllProvidersFailed(ProviderError):
    def __init__(self, errors: list[tuple[str, ProviderError]]):
        last = errors[-1][1]
        if len(errors) == 1:
            message = last.message
        else:
            message = "No provider could answer. " + " ".join(f"[{name}] {e.message}" for name, e in errors)
        super().__init__(last.kind, message, status=last.status)
        self.errors = errors


def backoff_delay(attempt_index: int, retry_after: float | None) -> float:
    cap = settings.chat_retry_after_cap_seconds
    if retry_after is not None:
        return min(retry_after, cap)
    return min(0.5 * (2 ** attempt_index), cap)


async def stream_with_fallback(
    attempts: list[Attempt], *, system: str, max_tokens: int, temperature: float | None = None,
    sleep: Sleep = asyncio.sleep,
) -> AsyncIterator[StreamEvent | ProviderSelected | Notice]:
    if not attempts:
        raise ProviderError("not_configured", "No AI provider is available.")
    errors: list[tuple[str, ProviderError]] = []
    for idx, attempt in enumerate(attempts):
        provider = attempt.provider
        if idx > 0:
            prev = errors[-1]
            yield Notice(f"{prev[0]} failed ({prev[1].kind}); trying {provider.label}.")
        yield ProviderSelected(provider.name, attempt.model, provider.kind)
        max_retries = max(0, settings.chat_max_retries)
        for retry in range(max_retries + 1):
            emitted = False
            try:
                async for ev in provider.stream_chat(
                    messages=list(attempt.messages), system=system, model=attempt.model,
                    max_tokens=max_tokens, temperature=temperature, api_key=attempt.api_key,
                ):
                    if ev.kind == "delta" and ev.text:
                        emitted = True
                    yield ev
                return  # success
            except ProviderError as exc:
                if emitted:
                    exc.after_output = True
                    raise
                if exc.kind == "rate_limit" and exc.retry_after is not None and exc.retry_after > settings.chat_retry_after_cap_seconds:
                    errors.append((provider.label, exc))
                    break
                if exc.retryable and retry < max_retries:
                    delay = backoff_delay(retry, exc.retry_after)
                    yield Notice(f"{provider.label} is busy ({exc.kind}); retrying in {delay:.1f}s.")
                    await sleep(delay)
                    continue
                errors.append((provider.label, exc))
                break
    raise AllProvidersFailed(errors)
