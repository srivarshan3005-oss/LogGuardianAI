from __future__ import annotations

from app.ai.chat.providers.anthropic_chat import AnthropicChat
from app.ai.chat.providers.base import ChatProvider
from app.ai.chat.providers.gemini_chat import GeminiChat
from app.ai.chat.providers.ollama_chat import OllamaChat
from app.ai.chat.providers.openai_style import OpenAIChat, OpenAICompatibleChat

CHAT_PROVIDERS: dict[str, ChatProvider] = {
    p.name: p for p in (OllamaChat(), AnthropicChat(), OpenAIChat(), GeminiChat(), OpenAICompatibleChat())
}


def get_chat_provider(name: str) -> ChatProvider | None:
    return CHAT_PROVIDERS.get(name)
