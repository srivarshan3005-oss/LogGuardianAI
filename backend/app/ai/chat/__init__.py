"""Milestone 1: universal multi-turn streaming chat.

Layering (outermost first):
  routers/conversations.py   HTTP + SSE, ownership checks
  ai/chat/runner.py          governance -> provider selection -> stream -> persist -> audit
  ai/chat/engine.py          retries, backoff, provider fallback
  ai/chat/providers/*        one adapter per wire protocol (OpenAI-style, Anthropic, Gemini, Ollama)

The older one-shot `app.ai.providers` layer (used by incident analysis, runbooks,
comms) is intentionally untouched.
"""
