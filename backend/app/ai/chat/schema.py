"""Provider-neutral types shared by every chat adapter."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Role = Literal["user", "assistant"]


@dataclass(frozen=True)
class ImagePart:
    """An image sent with a message (base64, no data: prefix)."""
    media_type: str
    data_b64: str


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str
    images: tuple[ImagePart, ...] = ()


@dataclass(frozen=True)
class Usage:
    """Token usage as REPORTED by the provider. None means the provider did not report it."""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass(frozen=True)
class StreamEvent:
    """kind == "delta": `text` holds new text. kind == "usage": `usage` is set.
    Adapters never emit "error"; they raise ProviderError instead."""
    kind: Literal["delta", "usage"]
    text: str = ""
    usage: Usage | None = None


ErrorKind = Literal[
    "auth", "rate_limit", "timeout", "unavailable", "bad_request",
    "model_not_found", "content_filtered", "not_configured", "blocked", "unknown",
]


class ProviderError(Exception):
    """A provider failure with a message that is SAFE to show to the end user.

    `message` never contains an API key or a request URL. The only provider-
    supplied text allowed in it is the short `detail` produced by
    `providers.base.extract_error_detail` (truncated, secret-redacted)."""

    # Set by the engine when some text had already been streamed before the failure.
    after_output: bool = False

    def __init__(self, kind: ErrorKind, message: str, *, status: int | None = None,
                 retryable: bool = False, retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status
        self.retryable = retryable
        self.retry_after = retry_after

    @classmethod
    def from_status(cls, provider_label: str, status: int, retry_after: float | None = None,
                    detail: str = "") -> "ProviderError":
        err = cls._from_status(provider_label, status, retry_after)
        if detail:
            err.message = f"{err.message} Provider said: {detail}"
            err.args = (err.message,)
        return err

    @classmethod
    def _from_status(cls, provider_label: str, status: int, retry_after: float | None = None) -> "ProviderError":
        if status in (401, 403):
            return cls("auth", f"{provider_label} rejected the API key (HTTP {status}). Check the key and its permissions.", status=status)
        if status == 404:
            return cls("model_not_found", f"{provider_label} could not find the requested model or endpoint (HTTP 404).", status=status)
        if status == 429:
            return cls("rate_limit", f"{provider_label} rate limit or quota reached (HTTP 429).",
                       status=status, retryable=True, retry_after=retry_after)
        if status == 408:
            return cls("timeout", f"{provider_label} timed out (HTTP 408).", status=status, retryable=True)
        if status >= 500:
            return cls("unavailable", f"{provider_label} is temporarily unavailable (HTTP {status}).",
                       status=status, retryable=True, retry_after=retry_after)
        if 400 <= status < 500:
            return cls("bad_request", f"{provider_label} rejected the request (HTTP {status}).", status=status)
        return cls("unknown", f"{provider_label} returned an unexpected status (HTTP {status}).", status=status)


@dataclass(frozen=True)
class ModelInfo:
    """Capability metadata. None means 'unknown / not verified' — never guessed."""
    id: str
    label: str
    provider: str
    streaming: bool = True
    vision: bool | None = None
    tools: bool | None = None
    context_window: int | None = None
    notes: str = ""


@dataclass
class ProviderHealth:
    provider: str
    configured: bool
    reachable: bool | None = None   # None = not checked / not applicable
    detail: str = ""
    models: list[ModelInfo] = field(default_factory=list)


@dataclass(frozen=True)
class ProviderSelected:
    """Engine event: this provider/model is now answering (emitted per attempt)."""
    provider: str
    model: str
    kind: str


@dataclass(frozen=True)
class Notice:
    """Engine event: a user-visible note, e.g. a retry or a fallback happened."""
    text: str
