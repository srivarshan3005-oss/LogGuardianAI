# AI Data Governance Guide

How to control what your organization sends to external AI providers.

## The settings endpoint

```
GET   /api/settings/ai-governance
PATCH /api/settings/ai-governance
```

Response/update shape:

```json
{
  "allow_external_ai": null,       // null = use app-wide default; true/false = explicit override
  "allowed_providers": null,       // null = no restriction; ["claude","openai"] = allow-list
  "consent_given_at": null,        // ISO timestamp, set via give_consent
  "consent_given_by": null,        // user id who gave consent
  "effective_external_ai_allowed": true   // the resolved value actually in effect right now
}
```

## Disabling external AI entirely

```bash
curl -X PATCH http://localhost:8000/api/settings/ai-governance \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"allow_external_ai": false}'
```

With this set, `effective_external_ai_allowed` becomes `false` and the
routing policy (`app/ai/providers/routing_policy.py`) returns only
`["heuristic"]` for every request from this organization — **no external
provider is ever attempted**, regardless of which keys are configured
server-side. This is enforced in code, not just documented as a preference.

## Restricting to specific providers

```bash
curl -X PATCH http://localhost:8000/api/settings/ai-governance \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"allowed_providers": ["claude"]}'
```

Only `claude` (plus the always-available heuristic fallback) will be tried,
even if OpenAI/Gemini keys are configured server-side.

## Recording consent

```bash
curl -X PATCH http://localhost:8000/api/settings/ai-governance \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"give_consent": true}'
```

Sets `consent_given_at`/`consent_given_by`. Phase 1 exposes the mechanism
and records it; a guided first-run consent UI flow is left for later
frontend polish, not a blocker to the underlying governance guarantee.

## Resetting to defaults

```bash
curl -X PATCH http://localhost:8000/api/settings/ai-governance \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"reset_to_default": true}'
```

Clears `allow_external_ai` and `allowed_providers` back to `null` (defer to
the app-wide default). Without this field, `PATCH` treats omitted/`null`
fields as "leave unchanged" — there was no way to explicitly clear a
previously-set value before this field was added; use it rather than trying
to `PATCH` with an explicit `null`.

## What gets redacted before any external send

See `docs/ARCHITECTURE_AI_LAYER.md`'s governance section for the full list
(AWS keys, generic API keys, bearer tokens, JWTs, private key blocks,
password fields). This is a best-effort filter, not a compliance guarantee.

## Audit trail

Every AI request — regardless of provider or whether it was blocked by
governance — is recorded in the audit log:

```
GET /api/audit-log?action=ai.request   (admin only)
```

Each entry includes the task, the provider that actually answered, which
classification tags were detected, which redaction patterns were applied,
whether external AI was allowed for that request, and the confidence score
(where applicable).

## Local-only processing

With `allow_external_ai: false`, the platform continues to function via the
heuristic engine — this is the "local-only processing mode" requirement:
no external AI call is made, but incident analysis, runbook generation, and
chat all still produce useful (if less sophisticated) answers, clearly
labeled with `source: "heuristic"`.
