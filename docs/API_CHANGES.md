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


---

# API Changes — Milestone 1

**No existing endpoint changed.** New, additive endpoints (full reference in
`docs/UNIVERSAL_CHAT.md`):

* `GET/POST /api/conversations`, `GET/PATCH/DELETE /api/conversations/{id}`
* `POST /api/conversations/{id}/messages`, `.../messages/{message_id}/edit`,
  `.../regenerate` — **Server-Sent Events** responses
* `GET/POST /api/conversation-folders`, `PATCH/DELETE /api/conversation-folders/{id}`
* `GET /api/ai/chat/models`, `GET /api/ai/chat/health`, `POST /api/ai/chat/test`

`GET /` (root status) now also reports `ollama` and `openai_compatible` under the
provider-configured flags. Audit-log `details` for AI requests may now include an
optional `extra` object (metadata only).

---

# API Changes — Milestone 2

**No existing endpoint changed.** New: `POST|GET /api/conversations/{id}/attachments`,
`GET|DELETE /api/attachments/{id}`, `GET /api/attachments/{id}/{text,search,download}`.
`POST /api/conversations/{id}/messages` and `.../edit` accept an optional `attachment_ids`
list; conversation message objects gain `attachments`. Reference: `docs/UNIVERSAL_CHAT.md`.


## Milestone 3 checkpoint — Assistant tools and web search

- `GET /api/assistant-tools/catalog` — authenticated read-only tool catalog and declared JSON input schemas.
- `POST /api/assistant-tools/{tool_name}/execute` — authenticated execution of one of the fixed read-only tools (`search_incidents`, `get_incident`, `search_logs`, `list_repositories`, `search_knowledge_base`). No arbitrary SQL or shell execution is accepted.
- `POST /api/assistant-tools/web-search` — authenticated search through configured SearXNG, Brave, or Tavily provider. External search follows the organization external-AI policy and query redaction. Results explicitly carry `citation_status=search_provider_results_not_page_fetched`; they are not independently verified page citations.
- Provider configuration: `SEARXNG_BASE_URL`, `BRAVE_SEARCH_API_KEY`, `TAVILY_API_KEY`.

This checkpoint does not yet integrate tools into the chat model loop or provide approval workflows, SSRF-safe page reading, or frontend activity/source UI. See `MILESTONE_3_REPORT.md`.

### Milestone 3 checkpoint — assistant tools

- `GET /api/assistant-tools/catalog` lists the fixed read-only tools and their JSON input schemas.
- `POST /api/assistant-tools/{tool_name}/execute` executes a fixed organization-scoped read tool.
- `POST /api/assistant-tools/web-search` runs a configured SearXNG, Brave, or Tavily search provider after governance checks and query redaction. Search results are not fetched pages and must not be presented as verified citations.
- Added `ask_repository` to the read-only catalog; it reuses indexed repository context and returns grounded file/symbol citations.
- Tool loop, per-user permissions, approval workflow, page fetching and citation verification remain unimplemented.


## Milestone 4 coding project API

All routes require the existing authenticated-user dependency and are scoped to the caller's organization.

- `POST /api/coding/projects/import` — multipart ZIP import (`file`, optional `name`).
- `GET /api/coding/projects` and `GET /api/coding/projects/{project_id}` — list/details.
- `GET /api/coding/projects/{project_id}/tree`, `/analysis`, `/findings`, `/checks`.
- `GET /api/coding/projects/{project_id}/files?path=...` — bounded text-file read.
- `POST /api/coding/projects/{project_id}/execute` — JSON `{ "command_id": "python.pytest" }`; only discovered fixed IDs are accepted.
- `GET /api/coding/projects/{project_id}/executions`.
- `POST /api/coding/projects/{project_id}/checkpoints`, `GET .../checkpoints`.
- `POST /api/coding/projects/{project_id}/patches` — JSON `{ "unified_diff": "..." }`.
- `GET /api/coding/projects/{project_id}/patches`.
- `POST /api/coding/projects/{project_id}/patches/{patch_id}/approve` — JSON `{ "approved": true|false }`; decision is one-time.
- `GET /api/coding/projects/{project_id}/repairs`.
- `POST /api/coding/projects/{project_id}/rollback/{checkpoint_id}`.

Patch proposals are not generated by an AI model in this build. `applied_unverified` is deliberately not equivalent to `FIXED`.

## Milestone 5 endpoints

- `GET /api/settings/preferences` — returns user-scoped persisted preferences and memory enabled state.
- `PATCH /api/settings/preferences` — validates and persists supported preference fields (`theme`, `default_provider`, `default_model`, `conversation_density`, `streaming`) and optional `memory_enabled`.
- `GET /api/memories` — list current user's saved memories.
- `POST /api/memories` — create a memory when memory is enabled; rejects credential-like content.
- `PATCH /api/memories/{memory_id}` — update an owned memory.
- `DELETE /api/memories/{memory_id}` — delete an owned memory.
- `GET /api/conversations/{conversation_id}/summary` — retrieve the source-attributed summary for an owned conversation, if generated.

All endpoints require existing authentication. User and organization filters are applied server-side. Audit records for memory changes contain action metadata only, not memory contents.

## Milestone 6 document intelligence additions

- `GET /api/conversations/{conversation_id}/attachments/search?q=...&limit=...` searches the current user's conversation attachments and returns source filename plus page/sheet/line references.
- `GET /api/attachments/{attachment_id}/tables/{table_index}.csv` exports a previously extracted PDF table. Both routes enforce existing attachment/conversation ownership checks.
- Attachment `meta` now includes extraction method, file type, processing duration, coarse quality, OCR page/confidence metadata and structured PDF tables when available.
- Existing attachment endpoints and BM25 search remain compatible.

## Milestone 7 multimodal APIs

- `GET /api/multimodal/capabilities` — authenticated capability and conservative vision model discovery.
- `GET /api/multimodal/provider-health` — explicit authenticated OpenAI multimodal provider health check.
- `POST /api/multimodal/transcribe` — multipart `conversation_id` + audio `file`; requires OpenAI configuration/BYOK and organization external-AI consent/policy.
- `POST /api/multimodal/speech` — multipart `conversation_id`, `text`, optional `voice` and `speed`; returns an authorized generated-file URL.
- `POST /api/multimodal/images/generate` — JSON `conversation_id` + `prompt`; explicit paid provider action, returns generated PNG metadata and URL.
- `POST /api/multimodal/files` — JSON `conversation_id`, `filename`, `format`, `content`; creates TXT/MD/PDF/DOCX/XLSX/CSV/JSON/PPTX.
- `GET /api/multimodal/files?conversation_id=...` — list generated artifacts for an owned conversation.
- `GET /api/multimodal/files/{file_id}` — authenticated owner/organization-scoped download.

Image chat continues through the existing attachment upload and conversation message APIs. The chat runner now blocks image-bearing messages unless the selected model has a verified vision capability. See `MULTIMODAL_AI.md` for consent, limits and limitations.


## Milestone 8

New JWTs include `iss`, `aud`, and optional `org` claims. Tokens minted before this change do not satisfy the required claims and must be reissued by signing in again. Gemini one-shot provider requests no longer carry API keys in query strings. No route response schema was intentionally changed.

## Milestone 9

- `GET /api/tasks?status=&limit=` lists workflow and agent runs initiated by the authenticated user in their organization.
- `GET /api/tasks/{task_id}` returns ownership-scoped execution detail.
- `POST /api/tasks/{task_id}/cancel` requests cancellation for eligible workflow runs. Cancellation is checked between workflow steps; agent runs are not cancellable through this endpoint.
- Workflow step definitions accept optional `depends_on: string[]`. Server validation rejects unknown IDs, self-dependencies and cycles.
