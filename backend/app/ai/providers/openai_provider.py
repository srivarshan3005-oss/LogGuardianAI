"""
OpenAI adapter. Implemented via direct REST calls (same pattern as the Claude
adapter) rather than the openai SDK, so the app isn't coupled to a specific
SDK version/shape — only this one file would need to change if that trade-off
is revisited later. See docs/ARCHITECTURE_AI_LAYER.md.
"""
import httpx

from app.ai.contracts import AIRequestContext
from app.ai.providers.base import AIProvider, log_provider_error
from app.config import settings


class OpenAIProvider(AIProvider):
    name = "openai"

    def is_configured(self) -> bool:
        return bool(settings.openai_api_key)

    async def complete(
        self,
        *,
        system: str,
        prompt: str,
        max_tokens: int = 1000,
        context: AIRequestContext | None = None,
        api_key_override: str | None = None,
    ) -> str | None:
        api_key = api_key_override or settings.openai_api_key
        if not api_key:
            return None

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": settings.openai_model,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(settings.openai_api_base, headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
                choices = data.get("choices", [])
                if not choices:
                    return None
                return choices[0].get("message", {}).get("content")
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            log_provider_error(self.name, exc)
            return None
