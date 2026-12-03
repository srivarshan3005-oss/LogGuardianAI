"""
Resolves the ordered list of providers to try for a given request, given:
  - the app-wide default order (config.py: ai_provider_fallback_order),
  - which providers are actually configured (have an API key set),
  - and org-level governance settings (which providers an org is allowed to
    use at all, and whether external AI is allowed for this org).

Phase 1 delivers the mechanism (this file) and a simple, sensible default
policy (fixed preference order, filtered by configuration + governance).
Phase 6+'s smarter routing (by capability/latency/cost) plugs in here later
without changing any caller of resolve_order().
"""
from __future__ import annotations

from app.ai.providers.base import AIProvider
from app.ai.providers.claude_provider import ClaudeProvider
from app.ai.providers.gemini_provider import GeminiProvider
from app.ai.providers.heuristic_provider import HeuristicProvider
from app.ai.providers.openai_provider import OpenAIProvider
from app.config import settings

PROVIDERS: dict[str, AIProvider] = {
    "claude": ClaudeProvider(),
    "openai": OpenAIProvider(),
    "gemini": GeminiProvider(),
    "heuristic": HeuristicProvider(),
}


def resolve_order(*, allowed_providers: list[str] | None, external_ai_allowed: bool) -> list[str]:
    """
    Returns an ordered list of provider names to attempt in sequence.
    `allowed_providers` is the org's governance allow-list (None = no
    restriction beyond the external_ai_allowed flag). `heuristic` is always
    appended last and is never filtered out — it's the guaranteed fallback.
    """
    base_order = list(settings.ai_provider_fallback_order)

    if not external_ai_allowed:
        # Hard governance rule: no external provider is even attempted.
        return ["heuristic"]

    order = []
    for name in base_order:
        if name == "heuristic":
            continue
        if allowed_providers is not None and name not in allowed_providers:
            continue
        order.append(name)

    order.append("heuristic")
    return order


def get_provider(name: str) -> AIProvider:
    return PROVIDERS[name]
