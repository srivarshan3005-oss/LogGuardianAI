# Universal Chat — Architecture & API (Milestone 1)

## Layers

```mermaid
flowchart TB
  UI["AssistantPage (React)<br/>Sidebar · Messages · Composer · ModelSelector"] --> Hook["useConversationChat<br/>(state machine)"]
  Hook --> Svc["chatService.js<br/>REST (axios) + SSE (fetch)"]
  Svc -->|HTTPS + Bearer JWT| Router["routers/conversations.py<br/>routers/chat_providers.py"]
  Router --> Conv["services/chat_conversations.py<br/>(ownership-scoped CRUD)"]
  Router --> Runner["ai/chat/runner.py<br/>governance → plan → stream → persist → audit"]
  Runner --> Gov["ai/governance<br/>consent · classifier · redactor · audit"]
  Runner --> Engine["ai/chat/engine.py<br/>retry · backoff · fallback"]
  Engine --> Ad["ai/chat/providers/*<br/>openai_style · anthropic · gemini · ollama"]
  Ad --> LLM[("Ollama / Claude / OpenAI / Gemini / compatible")]
  Conv --> DB[("PostgreSQL<br/>chat_folders · chat_conversations · chat_conversation_messages")]
  Runner --> DB
```

One chat turn:

```mermaid
sequenceDiagram
  participant B as Browser
  participant R as Router
  participant N as Runner
  participant E as Engine
  participant P as Provider
  B->>R: POST /conversations/{id}/messages
  R->>R: auth · ownership · validate · save user message
  R-->>B: 200 text/event-stream (meta)
  R->>N: run_turn(history)
  N->>N: org policy · redact for external · trim context
  N->>E: attempts[]
  E->>P: stream_chat
  P-->>E: deltas (+usage)
  E-->>B: provider / delta / usage events (via runner)
  N->>N: save assistant message · write audit row
  N-->>B: done
  Note over B,N: Closing the connection (Stop) cancels the task;<br/>`finally` saves the partial text as "stopped"
```

The older one-shot layer (`app/ai/providers`, `orchestrator.py`) is untouched.

## Data model (migration `m1a2b3c4d5e6`, additive)

| Table | Purpose |
|---|---|
| `chat_folders` | per-user folders (`UNIQUE(user_id, name)`) |
| `chat_conversations` | title, pinned, folder, last provider/model; `user_id` + `organization_id` |
| `chat_conversation_messages` | role, content, `status` (`complete`/`stopped`/`error`), provider, model, provider-reported token counts, `error_kind` |

Deleting a conversation deletes its messages (FK cascade). Deleting a folder
**keeps** its conversations (moved to "No folder"). The separate
`assistant_conversations` tables (repository assistant) are untouched.

## API

All endpoints require `Authorization: Bearer <access token>`. A conversation
or folder owned by someone else returns **404** (indistinguishable from a
missing one).

### Conversations & folders

| Method & path | Notes |
|---|---|
| `GET /api/conversations?q=&folder_id=&unfiled=&limit=&offset=` | `limit` 1–100 (default 50). `q` searches titles **and** message text, case-insensitive; `%`/`_` are literal. Pinned first, then most recently updated. Returns `{items,total,limit,offset}` |
| `POST /api/conversations` | `{title?, folder_id?}` → 201 |
| `GET /api/conversations/{id}` | includes `messages` |
| `PATCH /api/conversations/{id}` | `{title?, folder_id? (null un-files), pinned?}` |
| `DELETE /api/conversations/{id}` | 204; 409 if it is generating |
| `GET/POST /api/conversation-folders`, `PATCH/DELETE /api/conversation-folders/{id}` | duplicate name → 409 |

### Generation (Server-Sent Events)

| Method & path | Body |
|---|---|
| `POST /api/conversations/{id}/messages` | `{content, provider?, model?, fallback?, attachment_ids?}` (≤5 ids; files must belong to this conversation) |
| `POST /api/conversations/{id}/messages/{message_id}/edit` | same; **user** messages only; deletes all later messages, then regenerates (previous text is not kept — no branching yet) |
| `POST /api/conversations/{id}/regenerate` | `{provider?, model?, fallback?}`; replaces a trailing assistant reply |

* `provider` omitted or `"auto"` = server picks. `model` requires an explicit
  provider and must match `^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,119}$`
  (`CHAT_ALLOW_CUSTOM_MODELS=false` restricts to each provider's configured model).
* `content` ≤ `CHAT_MAX_MESSAGE_CHARS` (32,000). Rate limit `RATE_LIMIT_CHAT`
  (30/minute per client IP) → **429**. Concurrent generation in the same
  conversation → **409** (single-process guard; see limitations).

Response `Content-Type: text/event-stream`, `Cache-Control: no-cache, no-transform`,
`X-Accel-Buffering: no` (so nginx doesn't buffer the stream). Events:

| event | data |
|---|---|
| `meta` | `{conversation_id, user_message_id, assistant_message_id, title}` (first) |
| `provider` | `{provider, model, kind}` — sent again if a fallback happens |
| `notice` | `{text}` — retry / fallback / "older messages left out" |
| `delta` | `{text}` |
| `usage` | `{prompt_tokens, completion_tokens}` — only if the provider reports them |
| `done` | `{message, provider, model}` — the saved assistant message |
| `error` | `{kind, message, partial?, message_id?}` — safe to display |

`error.kind`: `auth`, `rate_limit`, `timeout`, `unavailable`, `bad_request`,
`model_not_found`, `content_filtered`, `not_configured`, `blocked`, `busy`, `unknown`.

**Stop generation** = the client closes the connection. The server cancels the
provider call and saves whatever was generated with `status: "stopped"`
(nothing is saved if no text had arrived).

### Attachments (Milestone 2)

| Method & path | Notes |
|---|---|
| `POST /api/conversations/{id}/attachments` | multipart `file`; **`Content-Length` required**; 201 with metadata (`kind`, `size_bytes`, `text_chars`, `page_count`, `warnings`, `truncated`, `meta`). 413 too large · 415 unsupported/disguised · 422 unreadable/empty/bomb · 409 count or quota · 411 no length |
| `GET /api/conversations/{id}/attachments`, `GET /api/attachments/{id}` | list / metadata |
| `GET /api/attachments/{id}/text?offset=&limit=` | the extracted text the assistant can read (limit ≤ 50,000) |
| `GET /api/attachments/{id}/search?q=&limit=` | ranked snippets with page/line locations |
| `GET /api/attachments/{id}/download` | original bytes as an attachment download |
| `DELETE /api/attachments/{id}` | deletes row and stored file |

Messages returned by `GET /api/conversations/{id}` include `attachments: [{id, filename, kind, size_bytes}]`.
New `notice` events can report trimmed attachment context and image handling.

### Providers

| Method & path | Notes |
|---|---|
| `GET /api/ai/chat/models` | providers, availability (`configured`, `permitted`, `reason`), models + capability metadata, Auto order. Cheap; live-lists Ollama models (3s timeout, failure is non-fatal) |
| `GET /api/ai/chat/health` | contacts each configured+permitted provider's free model-listing endpoint. Rate limited (`RATE_LIMIT_CHAT_ADMIN_OPS`=20/min) |
| `POST /api/ai/chat/test` | `{provider, model?}` → one tiny real completion through the governed path (uses your personal key if set); returns `{ok, latency_ms, reply_preview, usage, error, error_kind}`. Rate limited; audited as `provider_test` |

## Security properties (and how they're verified)

| Property | Mechanism | Test |
|---|---|---|
| No cross-user access | every query filters `user_id` + `organization_id` server-side; foreign ids → 404 | `test_users_cannot_access_each_others_conversations_or_folders` |
| Auth on every endpoint | `get_current_user_obj` | `test_all_endpoints_require_authentication` (13 routes) |
| External-AI policy & allow-list enforced | `build_plan` | `test_external_ai_disabled_*`, `test_org_allow_list_is_enforced`, `test_local_provider_still_works_*` |
| Redaction to external providers | `redact()` on the outbound copy only | `test_external_providers_get_redacted_text_*` |
| No content in audit log | audit `extra` carries metadata only | `test_audit_record_has_metadata_but_never_message_content` |
| No keys in responses/errors | fixed-string errors, scrubbed excerpts, header auth | `test_*_errors_are_classified_and_safe`, `test_models_endpoint_lists_providers_without_secrets` |
| Rendered output can't inject | no raw HTML; remote images blocked; links `noopener`; `javascript:` stripped | `MarkdownContent.test.jsx` (image test mutation-checked) |
| Rate limiting | `slowapi` on generation, health, test | live check (3/min → 4th = HTTP 429) + registration test |
| Input validation | Pydantic: length, model-id regex, provider names | `test_validation_errors` |
| Accessibility | roles, labels, focus management, `axe-core` audit | `AssistantPage.a11y.test.jsx` |

## Known limitations (Milestone 1)

* **The assistant sees chat text plus attached files/images** (Milestone 2, see
  `FILE_INTELLIGENCE.md`). It still has no web, code-execution, repository or
  incident-data access in chat (the system prompt says so and forbids claiming
  otherwise). Those arrive in Milestones 3–4; the existing repository assistant
  and incident chat are unchanged and still available.
* **Tool orchestration is not implemented** (no tools exist yet to orchestrate).
* **Long-conversation handling is truncation only** — oldest messages are
  dropped to fit an *estimated* budget (a notice is shown). No summarisation.
* Message **edit** discards the old branch (no version history).
* The "already generating" guard and `ACTIVE_CONVERSATIONS` are **per process**;
  multiple backend workers would need a shared lock (Redis/DB).
* Rate limits are keyed by client IP (existing project behaviour), so users
  behind one proxy share a bucket.
* Conversation titles are the first 60 characters of the first message (no
  LLM-generated titles).
* Search is `ILIKE` substring search (no ranking/full-text index).
* Not verified in a real browser or on a phone: layout/responsiveness are
  implemented with responsive CSS and DOM-tested, but no visual/E2E browser run
  was possible in the development sandbox.
