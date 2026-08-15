"""
The interface every AI provider adapter implements. No business logic
anywhere in the application is allowed to import a vendor SDK or call a
vendor API directly — everything goes through an implementation of this
interface, resolved by routing_policy.py. This is what makes the platform
provider-independent per the approved architectural amendment.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod

import httpx

from app.ai.contracts import AIRequestContext

logger = logging.getLogger("logguardian.ai")


def log_provider_error(provider_name: str, exc: Exception) -> None:
    """Logs a provider call failure with only the information needed to
    diagnose it — the exception's class name, and the HTTP status code when
    available — and deliberately NEVER the exception's string form or the
    request/response themselves.

    This isn't a stylistic choice: the Gemini adapter passes its API key as
    a URL query parameter (Google's own API requires this), and
    httpx.HTTPStatusError's __str__ includes the full request URL —
    confirmed empirically, e.g. "Client error '403 Forbidden' for url
    '...generateContent?key=<the actual key>'". Logging str(exc) or the
    exception object itself for any provider would risk leaking that key
    (or, for Claude/OpenAI, potentially other request detail) into the logs
    the moment someone "helpfully" adds %s formatting for exc instead of
    type(exc).__name__.
    """
    status_code = None
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code
    logger.warning(
        "AI provider %r call failed: %s%s", provider_name, type(exc).__name__,
        f" (HTTP {status_code})" if status_code is not None else "",
    )


class AIProvider(ABC):
    name: str = "base"

    @abstractmethod
    def is_configured(self) -> bool:
        """Whether this provider has what it needs (e.g. an API key) to be tried."""
        raise NotImplementedError

    @abstractmethod
    async def complete(
        self,
        *,
        system: str,
        prompt: str,
        max_tokens: int = 1000,
        context: AIRequestContext | None = None,
        api_key_override: str | None = None,
    ) -> str | None:
        """
        Returns raw text (expected to be a JSON object matching the shape
        requested in the prompt) or None if the call failed/was unavailable.
        Must never raise — callers treat exceptions as a bug in the adapter,
        not a signal to fall back; adapters catch their own provider-specific
        errors internally and return None.

        `api_key_override`, when provided, is used instead of the
        server-managed key from app/config.py for this one call — this is
        how a user's personal "Bring Your Own AI API Key" (see
        app/services/user_ai_settings.py) reaches the provider without a
        second AI implementation. Adapters must never log or persist it.
        """
        raise NotImplementedError
