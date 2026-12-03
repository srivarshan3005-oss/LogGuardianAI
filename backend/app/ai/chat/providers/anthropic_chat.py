"""Anthropic Messages API streaming adapter."""
from __future__ import annotations

from collections.abc import AsyncIterator

import httpx

from app.ai.chat.providers.base import (
    ChatProvider, iter_sse, normalize_alternating, parse_json_or_raise, translate_httpx_error,
)
from app.ai.chat.schema import ModelInfo, ProviderError, StreamEvent, Usage
from app.config import settings


class AnthropicChat(ChatProvider):
    name = "claude"
    label = "Anthropic Claude"
    kind = "external"

    def is_configured(self) -> bool:
        return bool(settings.anthropic_api_key)

    def credential(self, api_key_override):
        return api_key_override or settings.anthropic_api_key

    def default_model(self) -> str:
        return settings.anthropic_model

    def static_models(self) -> list[ModelInfo]:
        return [ModelInfo(id=settings.anthropic_model, label=settings.anthropic_model, provider=self.name,
                          notes="Configured default; capabilities not verified per model.")]

    @staticmethod
    def _wire(m) -> dict:
        if not m.images:
            return {"role": m.role, "content": m.content}
        blocks = [{"type": "image", "source": {"type": "base64", "media_type": i.media_type, "data": i.data_b64}} for i in m.images]
        if m.content:
            blocks.append({"type": "text", "text": m.content})
        return {"role": m.role, "content": blocks}

    def _headers(self, api_key: str | None) -> dict[str, str]:
        return {
            "x-api-key": self.credential(api_key),
            "anthropic-version": settings.anthropic_version,
            "content-type": "application/json",
        }

    async def stream_chat(self, *, messages, system, model, max_tokens, temperature, api_key) -> AsyncIterator[StreamEvent]:
        key = self.credential(api_key)
        turns = normalize_alternating(messages)
        if not turns:
            raise ProviderError("bad_request", f"{self.label} needs at least one user message.")
        body: dict = {
            "model": model, "max_tokens": max_tokens, "stream": True, "system": system,
            "messages": [self._wire(m) for m in turns],
        }
        if temperature is not None:
            body["temperature"] = temperature
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        try:
            async with self.client() as client:
                async with client.stream("POST", settings.anthropic_api_base, headers=self._headers(api_key), json=body) as resp:
                    await self.raise_for_error_response(resp, key, model)
                    async for event, data in iter_sse(resp):
                        obj = parse_json_or_raise(self.label, data)
                        etype = event or obj.get("type")
                        if etype == "message_start":
                            prompt_tokens = ((obj.get("message") or {}).get("usage") or {}).get("input_tokens")
                        elif etype == "content_block_delta":
                            delta = obj.get("delta") or {}
                            if delta.get("type") == "text_delta" and delta.get("text"):
                                yield StreamEvent("delta", text=delta["text"])
                        elif etype == "message_delta":
                            completion_tokens = (obj.get("usage") or {}).get("output_tokens", completion_tokens)
                            if (obj.get("delta") or {}).get("stop_reason") == "refusal":
                                raise ProviderError("content_filtered", f"{self.label} declined to answer this request.")
                        elif etype == "error":
                            etype2 = (obj.get("error") or {}).get("type", "")
                            if etype2 == "overloaded_error":
                                raise ProviderError("unavailable", f"{self.label} is overloaded right now.", retryable=True)
                            if etype2 == "rate_limit_error":
                                raise ProviderError("rate_limit", f"{self.label} rate limit reached.", retryable=True)
                            raise ProviderError("unknown", f"{self.label} reported an error while streaming ({etype2 or 'unknown'}).")
                        elif etype == "message_stop":
                            break
        except ProviderError:
            raise
        except httpx.HTTPError as exc:
            raise translate_httpx_error(self.label, exc) from None
        if prompt_tokens is not None or completion_tokens is not None:
            yield StreamEvent("usage", usage=Usage(prompt_tokens, completion_tokens))

    async def list_models(self, api_key: str | None) -> list[ModelInfo]:
        key = self.credential(api_key)
        url = settings.anthropic_api_base.rsplit("/messages", 1)[0] + "/models"
        try:
            async with self.client() as client:
                resp = await client.get(url, headers=self._headers(api_key))
                await self.raise_for_error_response(resp, key)
                data = resp.json()
        except ProviderError:
            raise
        except httpx.HTTPError as exc:
            raise translate_httpx_error(self.label, exc) from None
        except ValueError:
            raise ProviderError("unknown", f"{self.label} returned an unreadable model list.") from None
        items = data.get("data") if isinstance(data, dict) else None
        out = [ModelInfo(id=m["id"], label=m.get("display_name") or m["id"], provider=self.name)
               for m in (items or []) if isinstance(m, dict) and m.get("id")]
        return out or self.static_models()
