"""Ollama native /api/chat streaming adapter (NDJSON). Local provider:
free, open source, runs on the operator's own hardware."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from app.ai.chat.providers.base import ChatProvider, translate_httpx_error
from app.ai.chat.schema import ErrorKind, ModelInfo, ProviderError, StreamEvent, Usage
from app.config import settings


class OllamaChat(ChatProvider):
    name = "ollama"
    label = "Ollama (local)"
    kind = "local"

    def is_configured(self) -> bool:
        return bool(settings.ollama_enabled and settings.ollama_base_url)

    def default_model(self) -> str:
        return settings.ollama_model

    def static_models(self) -> list[ModelInfo]:
        return [ModelInfo(id=settings.ollama_model, label=settings.ollama_model, provider=self.name,
                          notes="Configured default. Must be pulled first: ollama pull <model>.")]

    def _url(self, path: str) -> str:
        return settings.ollama_base_url.rstrip("/") + path

    @staticmethod
    def _wire(m) -> dict:
        out = {"role": m.role, "content": m.content}
        if m.images:
            out["images"] = [i.data_b64 for i in m.images]
        return out

    async def stream_chat(self, *, messages, system, model, max_tokens, temperature, api_key) -> AsyncIterator[StreamEvent]:
        options: dict = {"num_predict": max_tokens}
        if temperature is not None:
            options["temperature"] = temperature
        body = {
            "model": model, "stream": True, "options": options,
            "messages": [{"role": "system", "content": system}] + [self._wire(m) for m in messages],
        }
        usage: Usage | None = None
        try:
            async with self.client() as client:
                async with client.stream("POST", self._url("/api/chat"), json=body) as resp:
                    if resp.status_code == 404:
                        await resp.aread()
                        raise ProviderError("model_not_found",
                                            f"Ollama does not have the model '{model}'. Install it with: ollama pull {model}", status=404)
                    await self.raise_for_error_response(resp, "", model)
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            obj = json.loads(line)
                        except ValueError:
                            raise ProviderError("unknown", "Ollama sent a malformed streaming response.") from None
                        if isinstance(obj, dict) and obj.get("error"):
                            err_text = str(obj["error"])[:200]
                            kind: ErrorKind = "model_not_found" if "not found" in err_text.lower() else "unknown"
                            raise ProviderError(kind, f"Ollama reported an error: {err_text}")
                        text = ((obj.get("message") or {}).get("content")) if isinstance(obj, dict) else None
                        if text:
                            yield StreamEvent("delta", text=text)
                        if isinstance(obj, dict) and obj.get("done"):
                            usage = Usage(obj.get("prompt_eval_count"), obj.get("eval_count"))
                            break
        except ProviderError:
            raise
        except httpx.HTTPError as exc:
            if isinstance(exc, httpx.ConnectError):
                raise ProviderError("unavailable", "Could not connect to Ollama. Is it running, and is OLLAMA_BASE_URL correct?", retryable=False) from None
            raise translate_httpx_error(self.label, exc) from None
        if usage is not None and (usage.prompt_tokens is not None or usage.completion_tokens is not None):
            yield StreamEvent("usage", usage=usage)

    async def list_models(self, api_key: str | None) -> list[ModelInfo]:
        try:
            async with self.client() as client:
                resp = await client.get(self._url("/api/tags"))
                await self.raise_for_error_response(resp, "")
                data = resp.json()
        except ProviderError:
            raise
        except httpx.ConnectError:
            raise ProviderError("unavailable", "Could not connect to Ollama. Is it running, and is OLLAMA_BASE_URL correct?") from None
        except httpx.HTTPError as exc:
            raise translate_httpx_error(self.label, exc) from None
        except ValueError:
            raise ProviderError("unknown", "Ollama returned an unreadable model list.") from None
        out = []
        for m in (data.get("models") if isinstance(data, dict) else None) or []:
            name = m.get("name")
            if name:
                size = (m.get("details") or {}).get("parameter_size")
                out.append(ModelInfo(id=name, label=f"{name}" + (f" ({size})" if size else ""), provider=self.name))
        return out
