"""
Google Gemini adapter, via the Generative Language REST API — same
direct-REST pattern as the other two adapters for consistency and
testability (see openai_provider.py for the rationale).
"""
import httpx

from app.ai.contracts import AIRequestContext
from app.ai.providers.base import AIProvider, log_provider_error
from app.config import settings


class GeminiProvider(AIProvider):
    name = "gemini"

    def is_configured(self) -> bool:
        return bool(settings.google_api_key)

    async def complete(
        self,
        *,
        system: str,
        prompt: str,
        max_tokens: int = 1000,
        context: AIRequestContext | None = None,
        api_key_override: str | None = None,
    ) -> str | None:
        api_key = api_key_override or settings.google_api_key
        if not api_key:
            return None

        url = f"{settings.google_api_base}/{settings.google_model}:generateContent?key={api_key}"
        body = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(url, json=body)
                resp.raise_for_status()
                data = resp.json()
                candidates = data.get("candidates", [])
                if not candidates:
                    return None
                parts = candidates[0].get("content", {}).get("parts", [])
                text = "\n".join(p.get("text", "") for p in parts if p.get("text"))
                return text or None
        except (httpx.HTTPError, KeyError, ValueError, IndexError) as exc:
            # NEVER log str(exc) or the exception object here: the API key
            # is part of the request URL (Google's API requires it as a
            # query param, not a header), and httpx.HTTPStatusError's
            # string form includes the full URL. log_provider_error only
            # ever emits the exception class name + status code.
            log_provider_error(self.name, exc)
            return None
