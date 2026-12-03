"""Streaming chat adapter interface plus the shared HTTP/SSE helpers.

Every adapter: streams text deltas, reports usage when the provider does,
raises ProviderError (never a raw httpx exception) with an end-user-safe
message, and never logs or returns credentials.
"""
from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Literal

import httpx

from app.ai.chat.schema import ChatMessage, ModelInfo, ProviderError, ProviderHealth, StreamEvent
from app.ai.governance.redactor import redact
from app.config import settings

logger = logging.getLogger("logguardian.ai.chat")

MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,119}$")
_DETAIL_MAX = 200


def parse_retry_after(value: str | None) -> float | None:
    """Seconds form only (the HTTP-date form is ignored -> None)."""
    if not value:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def extract_error_detail(body: bytes | str | None, secrets: tuple[str, ...] = ()) -> str:
    """Pulls a short human-readable reason out of a provider error body.
    Returns '' if nothing safe/useful is found. Truncated, secret-redacted,
    and any literal credential passed in `secrets` is scrubbed."""
    if not body:
        return ""
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return ""
    text = ""
    if isinstance(data, dict):
        err = data.get("error", data)
        if isinstance(err, str):
            text = err
        elif isinstance(err, dict):
            text = str(err.get("message") or err.get("type") or err.get("code") or "")
    text = " ".join(text.split())
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    text, _ = redact(text)
    return text[:_DETAIL_MAX]


def translate_httpx_error(label: str, exc: Exception) -> ProviderError:
    """Maps transport-level failures to ProviderError WITHOUT str(exc) — an
    httpx error string can contain the full request URL (and with Gemini's
    legacy query-param auth, the API key)."""
    if isinstance(exc, (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)):
        return ProviderError("timeout", f"{label} did not respond in time.", retryable=True)
    if isinstance(exc, httpx.ConnectError):
        return ProviderError("unavailable", f"Could not connect to {label}. Is the service reachable?", retryable=True)
    if isinstance(exc, (httpx.RemoteProtocolError, httpx.ReadError)):
        return ProviderError("unavailable", f"The connection to {label} was interrupted.", retryable=True)
    return ProviderError("unavailable", f"Network error while contacting {label} ({type(exc).__name__}).", retryable=True)


async def iter_sse(resp: httpx.Response) -> AsyncIterator[tuple[str | None, str]]:
    """Yields (event_name, data) for each SSE message. Comment lines are ignored."""
    event: str | None = None
    data_lines: list[str] = []
    async for raw in resp.aiter_lines():
        line = raw.rstrip("\r")
        if line == "":
            if data_lines:
                yield event, "\n".join(data_lines)
            event, data_lines = None, []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip(" "))
    if data_lines:
        yield event, "\n".join(data_lines)


def parse_json_or_raise(label: str, data: str) -> dict:
    try:
        obj = json.loads(data)
    except ValueError:
        raise ProviderError("unknown", f"{label} sent a malformed streaming response.") from None
    if not isinstance(obj, dict):
        raise ProviderError("unknown", f"{label} sent an unexpected streaming response.")
    return obj


class ChatProvider(ABC):
    name: str = "base"
    label: str = "Base"
    kind: Literal["external", "local"] = "external"
    # Tests inject an httpx.MockTransport here; production leaves it None.
    transport: httpx.AsyncBaseTransport | None = None

    # ----- configuration -------------------------------------------------
    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def default_model(self) -> str: ...

    @abstractmethod
    def static_models(self) -> list[ModelInfo]: ...

    def credential(self, api_key_override: str | None) -> str:
        return api_key_override or ""

    # ----- network -------------------------------------------------------
    def client(self) -> httpx.AsyncClient:
        timeout = httpx.Timeout(
            connect=settings.chat_connect_timeout_seconds, read=settings.chat_read_timeout_seconds,
            write=30.0, pool=10.0,
        )
        return httpx.AsyncClient(timeout=timeout, transport=self.transport)

    async def raise_for_error_response(self, resp: httpx.Response, api_key: str, model: str = "") -> None:
        if resp.status_code < 400:
            return
        body = await resp.aread()
        detail = extract_error_detail(body, (api_key,))
        raise ProviderError.from_status(
            self.label, resp.status_code, parse_retry_after(resp.headers.get("retry-after")), detail,
        )

    @abstractmethod
    def stream_chat(
        self, *, messages: list[ChatMessage], system: str, model: str, max_tokens: int,
        temperature: float | None, api_key: str | None,
    ) -> AsyncIterator[StreamEvent]:
        """Async generator of StreamEvent. Raises ProviderError."""

    async def list_models(self, api_key: str | None) -> list[ModelInfo]:
        return self.static_models()

    async def health(self, api_key: str | None) -> ProviderHealth:
        if not self.is_configured() and not api_key:
            return ProviderHealth(self.name, configured=False, detail="Not configured.")
        try:
            models = await self.list_models(api_key)
        except ProviderError as exc:
            return ProviderHealth(self.name, configured=True, reachable=False, detail=exc.message)
        return ProviderHealth(self.name, configured=True, reachable=True,
                              detail=f"Reachable; {len(models)} model(s) listed.", models=models)


def normalize_alternating(messages: list[ChatMessage]) -> list[ChatMessage]:
    """Anthropic/Gemini require strictly alternating roles starting with 'user'.
    Merges consecutive same-role turns and drops leading assistant turns."""
    out: list[ChatMessage] = []
    for m in messages:
        if not m.content.strip() and not m.images:
            continue
        if out and out[-1].role == m.role:
            out[-1] = ChatMessage(m.role, (out[-1].content + "\n\n" + m.content).strip(), out[-1].images + m.images)
        else:
            out.append(m)
    while out and out[0].role != "user":
        out.pop(0)
    return out
