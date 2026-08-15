"""
Anthropic Claude adapter. This is the same real integration that previously
lived directly in app/services/ai_service.py — moved here unchanged in
behavior, now reached only through the AIProvider interface.
"""
import httpx

from app.ai.contracts import AIRequestContext
from app.ai.providers.base import AIProvider, log_provider_error
from app.config import settings


class ClaudeProvider(AIProvider):
    name = "claude"

    def is_configured(self) -> bool:
        return bool(settings.anthropic_api_key)

    async def complete(
        self,
        *,
        system: str,
        prompt: str,
        max_tokens: int = 1000,
        context: AIRequestContext | None = None,
        api_key_override: str | None = None,
    ) -> str | None:
        api_key = api_key_override or settings.anthropic_api_key
        if not api_key:
            return None

        headers = {
            "x-api-key": api_key,
            "anthropic-version": settings.anthropic_version,
            "content-type": "application/json",
        }
        body = {
            "model": settings.anthropic_model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
        }

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(settings.anthropic_api_base, headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
                text_blocks = [b["text"] for b in data.get("content", []) if b.get("type") == "text"]
                return "\n".join(text_blocks) if text_blocks else None
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            log_provider_error(self.name, exc)
            return None
