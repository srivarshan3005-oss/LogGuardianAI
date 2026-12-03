"""Google Gemini streamGenerateContent (SSE) adapter. The API key is sent in the
x-goog-api-key header, never in the URL, so it cannot leak through URLs in logs
or exception strings."""
from __future__ import annotations

from collections.abc import AsyncIterator

import httpx

from app.ai.chat.providers.base import (
    ChatProvider, iter_sse, normalize_alternating, parse_json_or_raise, translate_httpx_error,
)
from app.ai.chat.schema import ModelInfo, ProviderError, StreamEvent, Usage
from app.config import settings


class GeminiChat(ChatProvider):
    name = "gemini"
    label = "Google Gemini"
    kind = "external"

    def is_configured(self) -> bool:
        return bool(settings.google_api_key)

    def credential(self, api_key_override):
        return api_key_override or settings.google_api_key

    def default_model(self) -> str:
        return settings.google_model

    def static_models(self) -> list[ModelInfo]:
        return [ModelInfo(id=settings.google_model, label=settings.google_model, provider=self.name,
                          notes="Configured default; capabilities not verified per model. Free tier has quotas.")]

    @staticmethod
    def _parts(m) -> list[dict]:
        parts = [{"inlineData": {"mimeType": i.media_type, "data": i.data_b64}} for i in m.images]
        if m.content:
            parts.append({"text": m.content})
        return parts

    def _headers(self, api_key: str | None) -> dict[str, str]:
        return {"x-goog-api-key": self.credential(api_key), "content-type": "application/json"}

    async def stream_chat(self, *, messages, system, model, max_tokens, temperature, api_key) -> AsyncIterator[StreamEvent]:
        key = self.credential(api_key)
        turns = normalize_alternating(messages)
        if not turns:
            raise ProviderError("bad_request", f"{self.label} needs at least one user message.")
        gen_cfg: dict = {"maxOutputTokens": max_tokens}
        if temperature is not None:
            gen_cfg["temperature"] = temperature
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user" if m.role == "user" else "model", "parts": self._parts(m)} for m in turns],
            "generationConfig": gen_cfg,
        }
        url = f"{settings.google_api_base}/{model}:streamGenerateContent?alt=sse"
        usage: Usage | None = None
        emitted = False
        try:
            async with self.client() as client:
                async with client.stream("POST", url, headers=self._headers(api_key), json=body) as resp:
                    await self.raise_for_error_response(resp, key, model)
                    async for _event, data in iter_sse(resp):
                        obj = parse_json_or_raise(self.label, data)
                        block = (obj.get("promptFeedback") or {}).get("blockReason")
                        if block:
                            raise ProviderError("content_filtered", f"{self.label} blocked the prompt ({block}).")
                        for cand in obj.get("candidates") or []:
                            for part in (cand.get("content") or {}).get("parts") or []:
                                if part.get("text"):
                                    emitted = True
                                    yield StreamEvent("delta", text=part["text"])
                            if cand.get("finishReason") in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT") and not emitted:
                                raise ProviderError("content_filtered", f"{self.label} stopped the response ({cand['finishReason']}).")
                        um = obj.get("usageMetadata")
                        if um:
                            usage = Usage(um.get("promptTokenCount"), um.get("candidatesTokenCount"))
        except ProviderError:
            raise
        except httpx.HTTPError as exc:
            raise translate_httpx_error(self.label, exc) from None
        if usage is not None:
            yield StreamEvent("usage", usage=usage)

    async def list_models(self, api_key: str | None) -> list[ModelInfo]:
        key = self.credential(api_key)
        try:
            async with self.client() as client:
                resp = await client.get(f"{settings.google_api_base}?pageSize=100", headers=self._headers(api_key))
                await self.raise_for_error_response(resp, key)
                data = resp.json()
        except ProviderError:
            raise
        except httpx.HTTPError as exc:
            raise translate_httpx_error(self.label, exc) from None
        except ValueError:
            raise ProviderError("unknown", f"{self.label} returned an unreadable model list.") from None
        out = []
        for m in (data.get("models") if isinstance(data, dict) else None) or []:
            if "generateContent" in (m.get("supportedGenerationMethods") or []) and m.get("name"):
                mid = m["name"].removeprefix("models/")
                out.append(ModelInfo(id=mid, label=m.get("displayName") or mid, provider=self.name,
                                     context_window=m.get("inputTokenLimit")))
        return out or self.static_models()
