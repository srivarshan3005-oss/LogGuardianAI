"""OpenAI chat-completions wire protocol: used for OpenAI itself and for any
OpenAI-compatible server (Groq, OpenRouter, LM Studio, vLLM, llama.cpp, ...)."""
from __future__ import annotations

from collections.abc import AsyncIterator

import json

import httpx

from app.ai.chat.providers.base import (
    ChatProvider, extract_error_detail, iter_sse, parse_json_or_raise, translate_httpx_error,
)
from app.ai.chat.schema import ModelInfo, ProviderError, StreamEvent, Usage
from app.config import settings


class OpenAIStyleChat(ChatProvider):
    # Official OpenAI newer models require max_completion_tokens; generic servers
    # expect the classic max_tokens.
    token_param = "max_tokens"

    def chat_url(self) -> str:
        raise NotImplementedError

    def models_url(self) -> str:
        raise NotImplementedError

    def auth_headers(self, api_key: str | None) -> dict[str, str]:
        key = self.credential(api_key)
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    @staticmethod
    def _wire(m) -> dict:
        if not m.images:
            return {"role": m.role, "content": m.content}
        parts = [{"type": "text", "text": m.content}] if m.content else []
        parts += [{"type": "image_url", "image_url": {"url": f"data:{i.media_type};base64,{i.data_b64}"}} for i in m.images]
        return {"role": m.role, "content": parts}

    async def stream_chat(self, *, messages, system, model, max_tokens, temperature, api_key) -> AsyncIterator[StreamEvent]:
        key = self.credential(api_key)
        body: dict = {
            "model": model,
            "stream": True,
            "stream_options": {"include_usage": True},
            self.token_param: max_tokens,
            "messages": [{"role": "system", "content": system}] + [self._wire(m) for m in messages],
        }
        if temperature is not None:
            body["temperature"] = temperature
        usage: Usage | None = None
        try:
            async with self.client() as client:
                async with client.stream("POST", self.chat_url(), headers=self.auth_headers(api_key), json=body) as resp:
                    await self.raise_for_error_response(resp, key, model)
                    async for _event, data in iter_sse(resp):
                        if data.strip() == "[DONE]":
                            break
                        obj = parse_json_or_raise(self.label, data)
                        if "error" in obj and not obj.get("choices"):
                            detail = extract_error_detail(json.dumps(obj), (key,))
                            raise ProviderError("unknown", f"{self.label} reported an error while streaming."
                                                + (f" Provider said: {detail}" if detail else ""))
                        if obj.get("usage"):
                            u = obj["usage"]
                            usage = Usage(u.get("prompt_tokens"), u.get("completion_tokens"))
                        for choice in obj.get("choices") or []:
                            text = (choice.get("delta") or {}).get("content")
                            if text:
                                yield StreamEvent("delta", text=text)
                            if choice.get("finish_reason") == "content_filter":
                                raise ProviderError("content_filtered", f"{self.label} stopped the response due to its content filter.")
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
                resp = await client.get(self.models_url(), headers=self.auth_headers(api_key))
                await self.raise_for_error_response(resp, key)
                data = resp.json()
        except ProviderError:
            raise
        except httpx.HTTPError as exc:
            raise translate_httpx_error(self.label, exc) from None
        except ValueError:
            raise ProviderError("unknown", f"{self.label} returned an unreadable model list.") from None
        items = data.get("data") if isinstance(data, dict) else None
        out = [ModelInfo(id=m["id"], label=m["id"], provider=self.name) for m in (items or []) if isinstance(m, dict) and m.get("id")]
        return out or self.static_models()


class OpenAIChat(OpenAIStyleChat):
    name = "openai"
    label = "OpenAI"
    kind = "external"
    token_param = "max_completion_tokens"

    def is_configured(self) -> bool:
        return bool(settings.openai_api_key)

    def credential(self, api_key_override):
        return api_key_override or settings.openai_api_key

    def default_model(self) -> str:
        return settings.openai_model

    def chat_url(self) -> str:
        return settings.openai_api_base

    def models_url(self) -> str:
        base = settings.openai_api_base
        return base.rsplit("/chat/completions", 1)[0] + "/models" if "/chat/completions" in base else base.rstrip("/") + "/models"

    def static_models(self) -> list[ModelInfo]:
        return [ModelInfo(id=settings.openai_model, label=settings.openai_model, provider=self.name,
                          notes="Configured default; capabilities not verified per model.")]


class OpenAICompatibleChat(OpenAIStyleChat):
    name = "openai_compatible"

    @property
    def label(self) -> str:  # type: ignore[override]
        return settings.openai_compatible_label or "OpenAI-compatible"

    @property
    def kind(self) -> str:  # type: ignore[override]
        return "local" if settings.openai_compatible_is_local else "external"

    def is_configured(self) -> bool:
        return bool(settings.openai_compatible_base_url and settings.openai_compatible_model)

    def credential(self, api_key_override):
        return api_key_override or settings.openai_compatible_api_key

    def default_model(self) -> str:
        return settings.openai_compatible_model

    def chat_url(self) -> str:
        return settings.openai_compatible_base_url.rstrip("/") + "/chat/completions"

    def models_url(self) -> str:
        return settings.openai_compatible_base_url.rstrip("/") + "/models"

    def static_models(self) -> list[ModelInfo]:
        m = settings.openai_compatible_model
        return [ModelInfo(id=m, label=m, provider=self.name, notes="Configured default; capabilities unknown.")] if m else []
