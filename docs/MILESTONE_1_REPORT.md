# Milestone 1 Report — Universal AI Core

Branch: `dev/universal-assistant` (original preserved as commit `baseline` and as an untouched copy).

## 1. Baseline (Milestone 0) — measured, not assumed

Measured on the uploaded `LogGuardianAI-main.zip` against a real PostgreSQL 16.

| Check | Baseline result |
|---|---|
| Backend tests | 630 passed, **3 failed**, 1 skipped (634) |
| Frontend tests | 212 passed |
| Frontend lint | 0 warnings, 0 errors |
| Frontend build | succeeds |

Corrections to earlier claims: the Phase 1 report said 55 backend / 24 frontend
tests; the real numbers are 634 / 212. The upload was named
`LogGuardianAI-main.zip` (not `...Phase1.zip`) but contains the Phase 1 report.

**The 3 baseline failures** (`test_incident_prediction.py`) were date-dependent:
the tests pin "now" to 2026-08-01 while the service read the real clock, so
they passed or failed depending on the day the suite ran. Fix: one injectable
clock (`incident_prediction._utcnow()`, identical behaviour in production)
frozen by an autouse fixture in the tests. No assertion was weakened.

## 2. Result

| Check | Baseline | Milestone 1 |
|---|---|---|
| Backend tests | 630 ✓ / 3 ✗ / 1 skip | **735 ✓ / 0 ✗ / 1 skip** (+102 new) |
| Frontend tests | 212 ✓ | **309 ✓** in 35 files (+97 new) |
| Frontend lint (oxlint) | 0 / 0 | 0 / 0 |
| Frontend production build | ✓ | ✓ (assistant page is a separate lazy chunk, 377 kB / 116 kB gzip) |
| `python -m compileall` | — | clean |
| Alembic: empty DB → head → downgrade → head | — | ✓ (automated) |
| Live streaming run (real sockets) | — | ✓ |
| Live rate-limit run | — | ✓ |

The skipped test is the one already skipped at baseline.

Live runs (not mocks): `backend/scripts/verify_streaming_live.py` starts the
real app and a slow fake Ollama server and confirmed (a) 8 tokens arrived
spread over 2.81 s — genuinely incremental; (b) provider-reported usage
(12 in / 8 out) was stored; (c) closing the connection after 2 tokens saved
`"tok0 tok1 "` with status `stopped`, and the conversation worked again
afterwards. A separate run with `RATE_LIMIT_CHAT=3/minute` returned 200, 200,
200, then **HTTP 429** with a friendly message.

## 3. What was built

**Backend** (`backend/app/ai/chat/` + routers/services/models)
* Streaming, multi-turn provider interface with adapters: OpenAI-protocol
  (OpenAI and any OpenAI-compatible server), Anthropic, Gemini, **Ollama**.
* Engine: capped exponential backoff, `Retry-After`, retries and fallback
  strictly before the first token; clear combined errors.
* Runner: governance (external-AI policy, allow-list, redaction for external
  providers, personal API key), context trimming, persistence, per-turn audit.
* API: conversations/folders CRUD, search, SSE send / edit / regenerate,
  provider models / health / connection test. See `UNIVERSAL_CHAT.md`.
* Alembic migration `m1a2b3c4d5e6` (3 additive tables).
* Additive extension of `record_ai_request(..., extra=)` (backwards compatible).

**Frontend** (`/assistant`, `/assistant/:id`; nav item "AI Assistant")
* ChatGPT-style page: sidebar (new, search, folders, rename, pin, move,
  delete-with-confirm), streaming messages, Markdown + tables + syntax
  highlighting + code copy, stop / regenerate / edit / copy, provider & model
  selector, provider status dialog (health + test), empty/loading/error
  states, theme-aware, mobile drawer.
* Hardened rendering: no raw HTML, remote images blocked, safe links.

**Config/deploy:** new env settings, `.env.example`s, docker-compose
passthrough and an optional `ollama` profile.

## 4. Problems found and fixed during the milestone (honest log)

| Found by | Problem | Resolution |
|---|---|---|
| Baseline run | 3 date-dependent tests | injectable clock (above) |
| Self-review | A `NameError` in the runner (helper referenced a variable before assignment) | replaced with a proper dataclass before it ever ran |
| Module import | `chat/types.py` shadowed the stdlib `types` module when scripts ran in that folder | renamed `schema.py` |
| Strengthening a weak test | Explicit provider + `fallback=true` did **nothing** (plan held only the chosen provider), and the chosen model would have been forced on fallback providers | plan now = chosen provider then Auto order; model applies only to the chosen provider; test asserts both |
| Hook tests | **UI bug:** stopped/errored partial answers were saved with empty text because a state updater read a ref after it had been cleared | capture text before `setMessages`; covered by tests |
| axe-core | Reply headings skipped levels under the page `h1` (h1 → h4) | all reply headings render as `h2`; test added |
| Mutation check | Wanted proof the security test really guards image blocking | removed the override → test failed → restored → passes |
| Process slip | I ran `git stash` by mistake, moving uncommitted edits out of the tree | restored immediately with `git stash pop`; verified all files/markers; work then committed. No loss |
| Sandbox | PostgreSQL stopped between commands, causing spurious `OperationalError`s | restart helper; not a code issue |

## 5. Pre-existing findings (NOT changed in this milestone — for Milestone 8)

1. **Default admin password `changeme123` has no production guard.** Startup
   rejects the default JWT secret and AI-key encryption secret when
   `ENVIRONMENT=production`, but not the default admin password
   (`config.py`, `seed_data.py`; compose also defaults it). Conflicts with the
   "no default admin passwords in production" rule. Recommended: refuse to
   start (or force a reset) in production when it is unchanged.
2. **Startup seeding runs in production too** (`seed_logs`, `seed_knowledge_base`,
   `rebuild_incidents` on every boot).
3. **Vulnerable dependencies** (all in the original dependency set):
   `axios` (direct; 1.0–1.19 advisories) and `follow-redirects` — `npm audit fix`
   is available; `python-jose` 3.5.0 (PYSEC-2026-4298) and `ecdsa` 0.19.2
   (PYSEC-2026-1325) — no fixed versions published; migrating JWT handling to a
   maintained library is the likely path. Exploitability in this app was not assessed.
4. The **older** Gemini adapter (`app/ai/providers/gemini_provider.py`) sends the
   API key in the URL query string. Not changed; the new chat adapter uses a header.
5. `alembic check` reports drift on two older unique constraints
   (`code_embeddings.file_id`, `user_ai_settings.user_id` — constraint vs index
   naming). Harmless to behaviour; fix with a small migration.
6. Rate limiting is keyed by client IP (users behind one proxy share a bucket).
7. Several tests emit React `act(...)` warnings (existing `DiffDashboard` tests) — noise, not failures.

## 6. Not verified / limitations

* **No real provider was called.** Anthropic/OpenAI/Gemini/Ollama behaviour is
  verified only against mocked transports replicating their documented
  streaming formats (+ a fake Ollama over real sockets). First thing to do with
  real keys: **AI Assistant → Providers → Send test message**.
* **No real-browser run.** Responsive layout, theming and visual polish are
  implemented but unverified visually; accessibility is checked with axe-core
  markup rules only (no colour-contrast or screen-reader testing).
* **Docker not run** (none in the sandbox); compose changes only parse-checked.
* **Tool orchestration is not implemented** — no tools exist yet. The chat is
  honest about this (system prompt + UI note): it can't see files, browse,
  run code, or read incident data.
* No summarisation of long chats (truncation only); edit has no version history;
  concurrency guard is single-process; titles are first-60-chars.
* No type-checking run (project has no mypy/tsc setup); no load testing.

## 7. Files

See the generated list at the end of this file.

## 8. Next

Milestone 2 (file & document intelligence) has **not** been started, as instructed.

## Files changed since the original upload

**Created** (54)
```
backend/alembic/versions/m1a2b3c4d5e6_add_universal_chat.py
backend/app/ai/chat/__init__.py
backend/app/ai/chat/context.py
backend/app/ai/chat/engine.py
backend/app/ai/chat/prompts.py
backend/app/ai/chat/providers/__init__.py
backend/app/ai/chat/providers/anthropic_chat.py
backend/app/ai/chat/providers/base.py
backend/app/ai/chat/providers/gemini_chat.py
backend/app/ai/chat/providers/ollama_chat.py
backend/app/ai/chat/providers/openai_style.py
backend/app/ai/chat/registry.py
backend/app/ai/chat/runner.py
backend/app/ai/chat/schema.py
backend/app/routers/chat_providers.py
backend/app/routers/conversations.py
backend/app/schemas_chat.py
backend/app/services/chat_conversations.py
backend/scripts/verify_streaming_live.py
backend/tests/chat_fakes.py
backend/tests/test_chat_adapters.py
backend/tests/test_chat_api.py
backend/tests/test_chat_engine.py
backend/tests/test_chat_migration.py
docs/ACCEPTANCE_MATRIX.md
docs/AI_PROVIDERS.md
docs/MILESTONE_1_REPORT.md
docs/UNIVERSAL_CHAT.md
frontend/src/components/assistant/Composer.jsx
frontend/src/components/assistant/ConfirmDialog.jsx
frontend/src/components/assistant/ConversationSidebar.jsx
frontend/src/components/assistant/EmptyChat.jsx
frontend/src/components/assistant/MarkdownContent.jsx
frontend/src/components/assistant/MessageBubble.jsx
frontend/src/components/assistant/ModelSelector.jsx
frontend/src/components/assistant/ProviderStatusDialog.jsx
frontend/src/components/assistant/__tests__/Composer.test.jsx
frontend/src/components/assistant/__tests__/ConfirmDialog.test.jsx
frontend/src/components/assistant/__tests__/ConversationSidebar.test.jsx
frontend/src/components/assistant/__tests__/MarkdownContent.test.jsx
frontend/src/components/assistant/__tests__/MessageBubble.test.jsx
frontend/src/components/assistant/__tests__/ModelSelector.test.jsx
frontend/src/components/assistant/__tests__/ProviderStatusDialog.test.jsx
frontend/src/components/assistant/__tests__/helpers.js
frontend/src/hooks/__tests__/useConversationChat.test.jsx
frontend/src/hooks/useConversationChat.js
frontend/src/pages/AssistantPage.jsx
frontend/src/pages/__tests__/AssistantPage.a11y.test.jsx
frontend/src/pages/__tests__/AssistantPage.test.jsx
frontend/src/services/__tests__/chatService.test.js
frontend/src/services/__tests__/sse.test.js
frontend/src/services/chatService.js
frontend/src/services/sse.js
frontend/src/utils/clipboard.js
```

**Modified** (18)
```
.env.example
README.md
backend/.env.example
backend/app/ai/governance/audit.py
backend/app/config.py
backend/app/main.py
backend/app/models.py
backend/app/services/incident_prediction.py
backend/tests/test_incident_prediction.py
docker-compose.yml
docs/API_CHANGES.md
docs/CHANGELOG.md
docs/CONFIGURATION.md
frontend/package.json
frontend/src/App.jsx
frontend/src/api/apiClient.js
frontend/src/utils/constants.js
```

**Removed** (0)
```
```

(`frontend/package-lock.json` also changed: new dependencies listed in docs/AI_PROVIDERS.md.)
