"""A scriptable in-memory ChatProvider for tests (no network)."""
import asyncio

from app.ai.chat.providers.base import ChatProvider
from app.ai.chat.schema import ModelInfo, ProviderError, StreamEvent, Usage


class FakeProvider(ChatProvider):
    """`scripts` is a list; each call to stream_chat pops the next script (the last one repeats).
    A script is a list of items: str -> delta; ("usage", p, c); ProviderError/Exception -> raised;
    ("hang",) -> sleeps forever (for cancellation tests)."""

    def __init__(self, name="fake", kind="external", scripts=None, configured=True, label=None):
        self.name = name
        self.kind = kind
        self.label = label or f"Fake {name}"
        self.configured = configured
        self.scripts = scripts if scripts is not None else [["Hello", " world", ("usage", 5, 2)]]
        self.calls = []

    def is_configured(self):
        return self.configured

    def default_model(self):
        return f"{self.name}-model"

    def static_models(self):
        return [ModelInfo(id=self.default_model(), label=self.default_model(), provider=self.name)]

    async def stream_chat(self, *, messages, system, model, max_tokens, temperature, api_key):
        self.calls.append({"messages": list(messages), "system": system, "model": model,
                           "max_tokens": max_tokens, "api_key": api_key})
        idx = min(len(self.calls) - 1, len(self.scripts) - 1)
        for item in self.scripts[idx]:
            if isinstance(item, Exception):
                raise item
            if isinstance(item, str):
                yield StreamEvent("delta", text=item)
            elif item[0] == "usage":
                yield StreamEvent("usage", usage=Usage(item[1], item[2]))
            elif item[0] == "hang":
                await asyncio.sleep(3600)


def retryable(kind="unavailable", retry_after=None):
    return ProviderError(kind, f"{kind} happened", retryable=True, retry_after=retry_after)


def fatal(kind="auth"):
    return ProviderError(kind, f"{kind} problem")
