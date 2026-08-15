# AI Layer Architecture (Phase 1)

This document describes `backend/app/ai/` — the AI Provider Abstraction Layer,
the AI Data Governance Layer, and the unified `AIResponseContract` — added in
Phase 1. It's written for engineers extending this layer in later phases
(Phase 2's code intelligence, Phase 6's prediction, Phase 7's agents all plug
into the same seam described here).

## Why this exists

Before Phase 1, `app/services/ai_service.py` called the Claude API directly,
with Claude-specific request/response handling baked into three separate
router files (`analysis.py`, `chat.py`, `comms.py`). That meant: no way to
use a different AI provider without rewriting three call sites, no
consistent response shape, and no governance over what left the system.

Phase 1 replaces this with one orchestrator every feature calls, one
contract every feature returns, and one governance layer every request
passes through — regardless of which provider ultimately answers.

## Request flow

```
feature (router) -> app.ai.orchestrator.<task>(db, ..., organization_id, actor_user_id)
                       |
                       v
              1. classify content        (app/ai/governance/classifier.py)
              2. redact secrets          (app/ai/governance/redactor.py)
              3. resolve org governance  (app/ai/governance/consent.py)
              4. resolve provider order  (app/ai/providers/routing_policy.py)
              5. try providers in order  (app/ai/providers/*_provider.py)
              6. normalize response      (app/ai/reasoning/response_builder.py)
              7. write audit record      (app/ai/governance/audit.py)
                       |
                       v
              AIResponseContract (or a lighter task-specific tuple —
              see "Contract scope" below) returned to the caller
```

Every step above is a real module, not a TODO — `orchestrator.py` is the
only file that wires them together, and it's the only file any router
should import from `app.ai`.

## The AI Provider Abstraction Layer

`app/ai/providers/base.py` defines `AIProvider`, an abstract class with two
methods: `is_configured()` and `complete(system, prompt, max_tokens, context)`.
Four adapters implement it:

| Adapter | File | Configured when |
|---|---|---|
| Claude | `claude_provider.py` | `ANTHROPIC_API_KEY` is set |
| OpenAI | `openai_provider.py` | `OPENAI_API_KEY` is set |
| Gemini | `gemini_provider.py` | `GOOGLE_API_KEY` is set |
| Heuristic | `heuristic_provider.py` | always (no key needed) |

**No feature, router, or service outside this package ever imports a vendor
SDK or calls a vendor API directly.** If you need to add a fifth provider
(a local model, a new vendor), implement `AIProvider` in a new file under
`providers/`, register it in `routing_policy.PROVIDERS`, and nothing else in
the codebase changes.

The three LLM adapters are implemented via direct REST calls (`httpx`)
rather than each vendor's SDK. This is a deliberate trade-off: it avoids
coupling the app to a specific SDK version/shape, at the cost of the adapter
needing to track each vendor's REST API directly. If this trade-off is
revisited later, only the adapter file changes — `orchestrator.py` and every
caller are unaffected.

### The heuristic provider is different on purpose

The three LLM adapters take a free-text `system`/`prompt` and return raw
text. The heuristic provider ignores the prompt text and instead reads the
structured `context.extra` dict the caller built (e.g. the actual `Incident`
ORM object), because re-deriving structured meaning from free text it
already had in structured form would produce worse results, not better
abstraction. This is documented in `heuristic_provider.py` itself.

### Routing and fallback

`routing_policy.resolve_order(allowed_providers, external_ai_allowed)`
returns an ordered list of provider names to try. `orchestrator._run_provider_chain()`
tries each in order, skipping any that aren't configured, and stops at the
first one that returns non-`None`. `heuristic` is always appended last and
is never filtered out by governance — it's the guaranteed fallback that
keeps the app working with **zero AI provider keys configured**, exactly as
the original single-provider build did.

Phase 6+ can replace `resolve_order`'s current fixed-preference logic with
capability/latency/cost-aware routing without touching any caller.

## The AI Data Governance Layer

`app/ai/governance/` has four modules:

- **`classifier.py`** — tags outbound content (`secret_suspected`,
  `pii_suspected`, `code`, or `log`) via lightweight regex pattern matching.
  Not a machine-learning classifier; sufficient for Phase 1's needs.
- **`redactor.py`** — strips likely secrets (AWS keys, generic API keys,
  bearer tokens, JWTs, private key blocks, password fields) before content
  is sent to an external provider. **This is a best-effort filter, not a
  compliance guarantee** — it will not catch every possible secret shape.
  Phase 2's AI Secret Leak Scanner is expected to build on this module with
  more sophisticated detection, not duplicate it.
- **`consent.py`** — resolves what an organization has configured:
  `allow_external_ai` (or the app-wide default if unset) and
  `allowed_providers` (or no restriction if unset). Backed by
  `Organization.ai_settings` (JSONB).
- **`audit.py`** — writes one `AuditLog` row per AI request: task, provider
  used, classification tags, redactions applied, whether external AI was
  allowed, confidence score. This is what makes governance auditable rather
  than aspirational.

### The hard safety property

If an organization sets `allow_external_ai: false`, `routing_policy.resolve_order()`
returns `["heuristic"]` — **no external provider is even attempted**, not
just "discouraged." This is enforced in code (`resolve_order`'s early
return), not by convention.

## The AIResponseContract

`app/ai/contracts.py` defines `AIResponseContract` — the schema every
AI-touching feature is meant to return: `what_happened`, `why_it_happened`,
`root_cause`, `evidence[]`, `confidence_score`, `reasoning_summary`,
`assumptions[]`, `limitations[]`, `business_impact`, `technical_impact`,
`recommended_fix`, `alternative_fixes[]`, `code_suggestion`,
`prevention_strategy`, `related_incidents[]`, `related_documentation[]`,
`estimated_fix_time`, `difficulty_level`, `source`, `provider`.

### Contract scope in Phase 1 (a deliberate, documented judgment call)

The **full** contract is used for `orchestrator.analyze_incident()` — the
platform's primary "explain what happened" surface, and the one your
original request's example fields (what happened / why / root cause /
evidence / confidence...) most directly describes.

`generate_runbook()`, `chat()`, and `enhance_comms()` return lighter,
task-specific tuples (e.g. `(steps, source, provider)` for runbooks;
`(reply, source, provider)` for chat) rather than the full 19-field
contract. Forcing a conversational chat reply into `business_impact`,
`alternative_fixes`, etc. every turn would be poor UX for a fundamentally
different interaction shape. All four tasks still pass through the same
governance → routing → provider → audit pipeline — the difference is only
in the shape of the final *response returned to the caller*, not in how
it's produced or persisted: every task's result is written to `ai_responses`
either way (`analyze_incident` via `routers/analysis.py` directly, so it can
link `AnalysisResult.ai_response_id`; the other three via
`app/ai/persistence.py`'s `save_ai_response()`, called from the orchestrator
itself, since they have no dedicated cache table of their own to link from).

### Evidence is denormalized onto `AnalysisResult`, not just `EvidenceLink`

Every evidence citation on an incident analysis is written to two places:
the normalized `evidence_links` table (one row per citation, linked via
`ai_response_id`), and a denormalized `evidence` JSONB column directly on
`AnalysisResult` (mirroring how every other contract field —
`reasoning_summary`, `assumptions`, etc. — is already denormalized there).
The second copy is what `GET /api/incidents/{id}/analysis` actually returns
to the frontend; without it, `evidence` would exist in the database but
never reach the UI. Keep both in sync if you touch this code path.

If a later phase decides chat/runbook/comms should also carry the full
contract (e.g. to support a "show reasoning" toggle in chat), that's a
`reasoning/response_builder.py` change, not an architecture change.

### Evidence, not exact quotes

`response_builder.build_incident_analysis_prompt()` explicitly instructs the
LLM never to state something as fact it cannot support, and to put anything
inferred into `assumptions` rather than `root_cause`/`why_it_happened`. The
heuristic path (`normalize_heuristic_analysis`) is honest about being
pattern-matching, not reasoning — its `assumptions`/`limitations` explicitly
say so (see `heuristic_provider.py` and `response_builder.py`).

## Extending this layer

- **New provider**: implement `AIProvider` in `providers/`, add to
  `routing_policy.PROVIDERS`.
- **New governance rule**: add to `governance/consent.py`'s settings
  resolution, enforced in `routing_policy.resolve_order()`.
- **New AI-touching feature**: add a function to `orchestrator.py` following
  the existing pattern (classify → redact → resolve governance → resolve
  order → run chain → normalize → audit). Don't call a provider or the
  governance layer directly from a router.
