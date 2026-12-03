"""
Wraps the existing, deterministic app/services/heuristics.py as a provider so
it's reachable through the exact same AIProvider interface as Claude/OpenAI/
Gemini. This is the platform's guaranteed final fallback: it needs no API
key, makes no network call, and cannot be "unavailable" — one of Phase 1's
requirements is that the app keeps working end-to-end with zero AI keys
configured, exactly as it does today, and this preserves that unchanged.

Unlike the LLM adapters, this provider doesn't parse a free-text prompt back
into structured data — that would mean re-deriving information the caller
already has in structured form and would produce worse results. Instead it
reads the structured `context` object the orchestrator already built, which
is a deliberate, documented difference from the other adapters, not an
inconsistency.
"""
import json

from app.ai.contracts import AIRequestContext
from app.ai.providers.base import AIProvider
from app.services import heuristics


class HeuristicProvider(AIProvider):
    name = "heuristic"

    def is_configured(self) -> bool:
        return True  # always available, by design

    async def complete(
        self,
        *,
        system: str,
        prompt: str,
        max_tokens: int = 1000,
        context: AIRequestContext | None = None,
        api_key_override: str | None = None,  # unused — this provider needs no key, by design
    ) -> str | None:
        if context is None:
            return None

        if context.task == "analyze_incident":
            incident = context.extra.get("incident")
            related_services = context.extra.get("related_services", [])
            if incident is None:
                return None
            result = heuristics.analyze_incident(incident, related_services)
            return json.dumps(result)

        if context.task == "runbook":
            analysis = context.extra.get("analysis", {})
            steps = heuristics.generate_runbook_fallback(analysis)
            return json.dumps({"steps": steps})

        if context.task == "chat":
            question = context.extra.get("message", "")
            logs = context.extra.get("logs", [])
            incidents = context.extra.get("incidents", [])
            return heuristics.fallback_chat_answer(question, logs, incidents)

        if context.task == "repository_assistant":
            # The repository_assistant service already computed a full
            # deterministic answer (it needs DB access to do so, which this
            # provider interface deliberately doesn't have — see module
            # docstring above) and handed it through as a precomputed
            # result; this branch just packages it, exactly like the other
            # tasks above package their own precomputed heuristic output.
            result = context.extra.get("heuristic_result") or {}
            return json.dumps(result)


        # "comms" (message enhancement) has no deterministic equivalent —
        # the original template is already good output on its own, so the
        # orchestrator/comms router keeps it unchanged rather than forcing a
        # fake "heuristic enhancement" that wouldn't add real value.
        return None
