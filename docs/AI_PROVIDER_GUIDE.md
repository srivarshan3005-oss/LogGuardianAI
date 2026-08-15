# AI Provider Guide

How to configure the four supported AI providers, and how to add a new one.

## Configuring existing providers

Set the relevant key(s) in `backend/.env`. Any subset can be configured —
the app works correctly with zero, one, or all four.

```bash
# Claude (Anthropic)
ANTHROPIC_API_KEY=sk-ant-...
ANTHROPIC_MODEL=claude-sonnet-5

# OpenAI
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-5

# Google Gemini
GOOGLE_API_KEY=...
GOOGLE_MODEL=gemini-2.5-pro

# Order to try providers in (first configured one wins; "heuristic" is
# always available and does not need to be listed — it's appended
# automatically as the final fallback)
AI_PROVIDER_FALLBACK_ORDER=["claude","openai","gemini","heuristic"]
```

Check what's actually active at runtime:

```bash
curl http://localhost:8000/api/ai/providers/status -H "Authorization: Bearer $TOKEN"
```

## What happens with zero keys configured

Every AI-touching endpoint still works. The heuristic engine
(`app/services/heuristics.py`, wrapped by `app/ai/providers/heuristic_provider.py`)
answers instead — deterministic, pattern-based, no network call. This is the
same "works with zero setup" property the original single-provider build
had; Phase 1 generalizes it rather than removing it.

## What happens if a configured provider fails mid-request

The orchestrator tries the next provider in the resolved order automatically
(see `docs/ARCHITECTURE_AI_LAYER.md` for the full flow). If every configured
provider fails, the heuristic engine answers. A request is never left
without a response because of a provider outage.

## Adding a new provider

1. Create `backend/app/ai/providers/<name>_provider.py` implementing the
   `AIProvider` interface (`is_configured()`, `complete()`) — use
   `openai_provider.py` as the template; it's the simplest of the three.
2. Add any needed settings to `backend/app/config.py` (API key, model name,
   base URL).
3. Register the instance in `backend/app/ai/providers/routing_policy.py`'s
   `PROVIDERS` dict.
4. Add it to the default `AI_PROVIDER_FALLBACK_ORDER` if it should be tried
   by default.
5. Add a test in `backend/tests/test_ai_providers.py` following the existing
   pattern (configured/not-configured, graceful failure).

No other file needs to change — no router, no service, no orchestrator logic
references a specific provider by name outside `routing_policy.py`.

## Per-organization provider restrictions

Organizations can restrict which providers they're allowed to use via
`PATCH /api/settings/ai-governance` (`allowed_providers: ["claude"]`, for
example) or disable external AI entirely (`allow_external_ai: false`). See
`docs/AI_GOVERNANCE_GUIDE.md`.
