# API Changes — Phase 1

## Backward compatibility

**No existing endpoint URL changed.** Every response body that existed
before Phase 1 keeps every original field — Phase 1 only adds new optional
fields alongside them. Any existing API consumer continues to work
unmodified.

## Extended endpoints

### `GET /api/incidents/{id}/analysis`, `POST /api/incidents/{id}/runbook`

Response bodies gain new fields (all previously-existing fields unchanged):

**Analysis** (`AnalysisOut`) gains: `what_happened`, `why_it_happened`,
`technical_impact`, `alternative_fixes`, `evidence`, `reasoning_summary`, `assumptions`,
`limitations`, `related_incidents`, `related_documentation`,
`difficulty_level`, `estimated_fix_time`, `provider`.

**Runbook** (`RunbookOut`) gains: `provider`.

### `POST /api/chat/`

Response gains: `provider`.

### `POST /api/incidents/{id}/comms`

Response gains: `provider`.

## New endpoints

| Method | Path | Purpose | Auth |
|---|---|---|---|
| `GET` | `/api/settings/ai-governance` | View org AI privacy settings | User |
| `PATCH` | `/api/settings/ai-governance` | Update org AI privacy settings | User |
| `GET` | `/api/ai/providers/status` | Live provider configuration status | User |
| `GET` | `/api/audit-log` | Query the audit trail | Admin only |

See `docs/AI_GOVERNANCE_GUIDE.md` for the governance endpoints' request/
response shapes, and `docs/ARCHITECTURE_AI_LAYER.md` for what the audit log
records.

## Rate limiting (new)

`POST /api/auth/login`, `POST /api/auth/register`, and
`POST /api/auth/forgot-password` are now rate-limited (defaults: 10/min,
5/min, 5/min respectively — configurable via `.env`). Exceeding the limit
returns:

```json
HTTP 429
{"detail": "Too many requests. Please wait a moment and try again."}
```

No other endpoint is rate-limited in Phase 1.

## Internal-only changes (no API surface impact)

- `app/services/ai_service.py` is now a backward-compatible wrapper around
  `app/ai/orchestrator.py` — any code importing its original function
  signatures continues to work.
- `analysis_results.affected_services` and `.recovery_steps` (and
  `knowledge_base.recovery_steps`/`.tags`) moved from JSON-encoded text to
  native `JSONB` at the database layer — API response shapes for these
  fields (JSON arrays) are unchanged.
