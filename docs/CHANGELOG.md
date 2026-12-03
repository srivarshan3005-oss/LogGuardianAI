# Changelog

All notable changes to LogGuardian AI are documented here.

## [Release pass 3] — Local voice, AI-assisted analysis and site building, accessibility, live verification

### Added
- **Local offline voice**: Whisper (sherpa-onnx) speech-to-text and Piper text-to-speech, used first by `/api/multimodal/transcribe` and `/speech`; `scripts/install_local_voice.py` (pinned SHA-256); `setup.ps1 -WithVoice`. See `docs/LOCAL_VOICE.md`.
- **AI data interpretation** `POST /api/v1/data-analysis/interpret` with a numeric grounding check. See `docs/DATA_ANALYSIS.md`.
- **Website Builder**: AI draft (`/draft`) and a real Vite + React build (`/build`, `/build/download`) with post-build validation; `setup.ps1 -WithSiteBuilder`. See `docs/WEBSITE_BUILDER.md`.
- Live Ollama integration tests (`backend/tests/live`), a gateway-to-sandbox end-to-end test, a real-browser E2E harness (`e2e/`), jsdom axe tests over every page.
- `verify-project.ps1`: live-Ollama, `pip-audit` and `npm audit` steps. `check-environment.ps1`: Node 20.19+/22.12+, voice, FFmpeg, site toolchain, accurate sandbox message.

### Fixed
- Browser `MediaRecorder` WebM (no duration header) was rejected by the audio duration check.
- The stylesheet requested Google Fonts (third-party call); removed.
- Accessibility defects (labels, headings, landmarks, account-button name, colour contrast). See `docs/ACCESSIBILITY.md`.
- Stale text claiming microphone audio always goes to a cloud provider; environment check claimed the plugin sandbox needs Docker.

### Security / dependencies
- 5 dev-tooling npm advisories resolved (vite 8.4, vitest 4.1.12; lockfile regenerated with npm 11). `npm audit`, website-toolchain audit and `pip-audit` report 0.

## [Step 3] — Plugin marketplace UI and verification fixes

### Added
- React **Plugin marketplace** (`/marketplace`): browse metadata-only catalogue, inspect signed packages, install requests and approvals, installed-plugin management (configure, enable/disable, update, roll back, uninstall), version history, execution logs, audit and security views; role-based, accessible, responsive.
- Backend contract test pinning every API field the UI reads; migration `m12drift01` removing schema drift reported by `alembic check`, with a permanent drift test.
- `StepConfigError`: workflow step configuration errors (e.g. missing `query`) are now reported to the author; all other step errors stay redacted.

### Also in Step 3
- Marketplace UI: tool-call approvals panel (approve with confirmation / deny), host selection when updating `network:egress` plugins, success messages that state the status the server reports (install, update and rollback leave a plugin disabled).
- `scripts/live_marketplace_check.sh` and `npm run test:live`: live end-to-end verification through the real frontend service layer, real PostgreSQL and the real sandbox.
- Type-safety: removed duplicate infrastructure-sync settings in `config.py`, fixed Ollama error typing, and typing fixes in the plugin runtime; `mypy` (configured scope and `app/plugins`) is clean. Sandbox launcher now raises explicitly if its status pipe is not initialised (fail closed).

### Security
- Upgraded PyJWT 2.13.0 → 2.15.0 and axios 1.18.1 → 1.21.1 (transitively follow-redirects 1.16.3); `pip-audit` and `npm audit --omit=dev` report no known vulnerabilities.
- Dockerfile now `exec`s Uvicorn so it is PID 1 and receives SIGTERM.

### Fixed (tests stale against hardened behaviour; product checks unchanged)
- Production-secret, Gemini key-in-header, chat-migration, attachment (image consent/vision gate, `Popen` worker), API-integration incident seeding and frontend attachment-UI tests updated to assert the current, stricter behaviour.

## [Milestone 2] — File & document intelligence

### Added
- **Attach files to chats**: PDF, DOCX, XLSX, PPTX, CSV, text/config/source files, ZIP projects
  and images — with drag-and-drop, paste, progress, chips, and a preview showing exactly what
  the assistant can read (warnings, paging, search inside the file, download).
- **Isolated extraction**: parsing runs in a separate process with no secrets, an empty working
  directory, a timeout and (Linux/macOS) CPU/memory/file-size limits.
- **Safe ZIP inspection**: traversal/absolute/symlink/encrypted/nested entries never read; size,
  entry-count and compression-ratio limits; project report (languages, frameworks, dependencies,
  sensitive files, possible secrets by file:line, skipped entries).
- **Grounded answers**: relevance-ranked, page/sheet/slide/line-labelled context in delimited
  `<attachment>` blocks (untrusted-data instructions, redaction for external providers);
  images sent to vision-capable models via all four adapters.
- API: `/api/conversations/{id}/attachments`, `/api/attachments/{id}[/text|/search|/download]`;
  `attachment_ids` on message send/edit. Migration `m2b3c4d5e6f7`.
- Docs: `FILE_INTELLIGENCE.md`, `MILESTONE_2_REPORT.md`; acceptance matrix updated.
- Tests: +98 backend, +56 frontend (incl. real-worker upload tests and a11y audit of the new UI).

### Changed
- Assistant system prompt and empty state now state that attached files/images are readable
  (still no web or code execution).
- New backend dependencies: `pypdf`, `python-docx`, `openpyxl`, `python-pptx`, `defusedxml`, `Pillow`.

### Fixed (found during the milestone)
- XLSX failed for extension-less stored names; padded empty Excel cells; vulnerable `pypdf`
  6.17.0 replaced; unresolvable Pillow pin corrected.

## [Milestone 1] — Universal AI core (streaming chat)

### Added
- **AI Assistant** (`/assistant`): ChatGPT-style streaming chat with conversation
  history, search, folders, rename/pin/delete (with confirmation), message edit,
  regenerate, stop, copy, Markdown/tables/syntax highlighting, provider & model
  selection and a provider status/test dialog.
- **Streaming multi-turn provider layer** (`backend/app/ai/chat/`): adapters for
  OpenAI, any OpenAI-compatible server, Anthropic, Gemini and **Ollama (local, free)**;
  retry/backoff/`Retry-After`, pre-first-token fallback, provider-reported usage.
- New API: `/api/conversations`, `/api/conversation-folders`, `/api/ai/chat/{models,health,test}`
  (see `docs/UNIVERSAL_CHAT.md`). Migration `m1a2b3c4d5e6` (3 additive tables).
- Governance applied to chat: external-AI policy, provider allow-list, redaction
  for external providers, per-turn audit rows (metadata only, never content).
- Optional `ollama` docker-compose profile and new env settings.
- `docs/AI_PROVIDERS.md`, `docs/UNIVERSAL_CHAT.md`, `docs/ACCEPTANCE_MATRIX.md`,
  `docs/MILESTONE_1_REPORT.md`.
- Tests: +102 backend, +97 frontend (incl. an axe-core accessibility audit).

### Changed
- Sidebar label "AI chat" → "Incident chat" (same route `/chat`) to distinguish it
  from the new "AI Assistant".
- `record_ai_request` accepts an optional `extra` dict (backwards compatible).
- `apiClient.js` now also exports `API_URL`, `tryRefreshToken`, `notifyUnauthorized`
  (used by the SSE client; behaviour of existing code unchanged).

### Fixed
- 3 date-dependent tests in `test_incident_prediction.py` (injectable clock; no
  production behaviour change).

### Known issues
- See `docs/MILESTONE_1_REPORT.md` §5–6 (pre-existing security findings and
  verification limits).

## [Phase 1] — AI Foundation & Reasoning Engine

### Added
- **PostgreSQL** as the application's only database, replacing SQLite (which
  remains on disk as a read-only backup / migration source).
- **Alembic** migrations (`backend/alembic/`), starting from an initial
  schema migration plus a follow-up fixing incident foreign-key cascade
  behavior (see `docs/POSTGRES_MIGRATION.md`).
- **Native JSONB** columns replacing the previous JSON-encoded-as-text
  pattern (`analysis_results.affected_services`/`.recovery_steps`,
  `knowledge_base.recovery_steps`/`.tags`).
- **`organizations` table** and `organization_id` on every table (users,
  incidents, log entries, knowledge base, analysis results, and every new
  Phase 1 table) — multi-tenant-ready schema; enforcement is Phase 4 work.
- **`audit_log` table**, populated for every AI request from Phase 1 onward.
- **One-time SQLite → PostgreSQL data migration utility**
  (`backend/scripts/migrate_sqlite_to_postgres.py`) — preserves IDs,
  relationships, and timestamps; validates itself after running; never
  modifies the source file.
- **AI Provider Abstraction Layer** (`backend/app/ai/providers/`) — a single
  interface (`AIProvider`) with adapters for Claude, OpenAI, Gemini, and a
  deterministic heuristic fallback; configurable routing with automatic
  failover.
- **AI Data Governance Layer** (`backend/app/ai/governance/`) — content
  classification, secret redaction, per-organization consent/provider
  allow-listing, and a full audit trail for every AI request. Organizations
  can disable external AI entirely and fall back to local-only (heuristic)
  processing.
- **Unified `AIResponseContract`** (`backend/app/ai/contracts.py`) — what
  happened, why, root cause, evidence, confidence, reasoning summary,
  assumptions, limitations, business/technical impact, recommended and
  alternative fixes, prevention strategy, related incidents/documentation,
  estimated fix time, difficulty level, provider. Used in full by
  `GET /api/incidents/{id}/analysis`; lighter task-specific shapes are used
  for chat/runbook/comms (see `docs/ARCHITECTURE_AI_LAYER.md` for the
  rationale).
- **Rate limiting** on `/api/auth/login`, `/api/auth/register`,
  `/api/auth/forgot-password`.
- New endpoints: `GET`/`PATCH /api/settings/ai-governance`,
  `GET /api/ai/providers/status`, `GET /api/audit-log`.
- Shared frontend `AIResponseCard` component suite (`ConfidenceMeter`,
  `EvidenceList`, `ReasoningTimeline`, `AssumptionsPanel`, `LimitationsPanel`,
  `AlternativeFixes`, `RelatedIncidents`, `RelatedDocumentation`,
  `ProviderBadge`, `SourceIndicator`, `DifficultyIndicator`,
  `EstimatedFixTime`, `BusinessImpactCard`, `TechnicalImpactCard`,
  `RecommendedFixCard`, `PreventionCard`) — used by `AnalysisPage`,
  `ChatPage`, `CommsPage`.
- Backend test suite: 55 tests across providers, governance, orchestrator
  fallback, rate limiting, migration, and full regression coverage of every
  pre-existing endpoint.
- Frontend test suite (vitest + Testing Library): 24 component tests.

### Changed
- `app/services/ai_service.py` is now a backward-compatible wrapper around
  `app/ai/orchestrator.py` — original function signatures preserved.
- `routers/analysis.py`, `routers/chat.py`, `routers/comms.py` now call the
  orchestrator instead of calling Claude directly.
- `incident_builder.rebuild_incidents()` now groups by `(organization_id,
  service)` instead of `service` alone, and assigns `organization_id` to
  every created incident (previously left `NULL` — see Fixed).
- `AnalysisResult.incident_id` foreign key now has `ON DELETE CASCADE`;
  `LogEntry.incident_id` now has `ON DELETE SET NULL` (explicit, matching
  the app's existing rebuild behavior which PostgreSQL now enforces).

### Fixed
- `rebuild_incidents()` violated a foreign-key constraint on PostgreSQL that
  SQLite had silently permitted (deleting incidents referenced by cached
  analysis results). Only surfaced once real foreign-key enforcement was in
  place — see `docs/POSTGRES_MIGRATION.md`.
- Incidents were being created with no `organization_id` at all.
- `affected_services` in the analysis response could contain duplicate
  service names.
- No way to reset AI governance settings back to the app-wide default once
  explicitly overridden — added `reset_to_default`.
- `AnalysisResult.recovery_steps` stopped being populated after the Phase 1
  refactor (the new contract doesn't carry this field), silently breaking
  runbook generation for any incident with a cached analysis. Recovery steps
  are now recomputed deterministically regardless of which provider produced
  the root-cause analysis.

### Known limitations (see Phase 1 completion report for full detail)
- Multi-tenant isolation is schema-ready but not yet enforced at the query
  layer (Phase 4 scope, as planned).
- Redaction is regex-based and best-effort, not a compliance guarantee.
- OpenAI and Gemini adapters are implemented and unit-tested but not
  verified against live vendor APIs in this environment (no network access
  to those domains in the build sandbox) — Claude was verified live.

## 2026-11-27 — Milestone 3 implementation checkpoint

- Added authenticated fixed read-only assistant tool catalog and execution API for incidents, logs, repositories, and knowledge base data.
- Added optional SearXNG, Brave Search, and Tavily search adapters with external-AI governance, query redaction, bounded results, and metadata-only audit records.
- See `MILESTONE_3_REPORT.md` for the exact implementation boundary and unimplemented acceptance criteria.

## 2026-11-27 — Milestone 3 checkpoint

- Added authenticated, fixed-schema, organization-scoped read-only assistant tool endpoints and six tools, including repository Q&A.
- Added configurable SearXNG, Brave Search API, and Tavily search adapters with external-AI governance, query redaction, bounded results, and metadata-only audit.
- This is a checkpoint only: autonomous tool-calling, permissions/approvals, safe page fetching, verified citations, and frontend integration are not complete.


## Milestone 4 (initial integration)

- Added organization-scoped coding project persistence, ZIP import and static indexing.
- Added Docker-only allowlisted check execution with explicit NOT AVAILABLE behavior.
- Added findings, patch proposal/decision endpoints, execution history and checkpoint/rollback records.
- Added the Coding Projects React page and navigation.
- Added an additive Alembic migration and live HTTP smoke harness.
- See `MILESTONE_4_REPORT.md` and `ACCEPTANCE_MATRIX.md` for incomplete work and blocked verification.

## Milestone 5 (in progress / partial implementation)

- Added additive conversation summary, user memory, and user preference schema.
- Added source-attributed deterministic long-conversation summaries and a summary API/UI indicator.
- Added opt-in memory CRUD, keyword relevance retrieval, credential-pattern rejection, and metadata-only audit events.
- Added persisted user preference API and Settings memory controls.
- Tool permission management and message version history are explicitly not implemented; see the Milestone 5 report.

## Milestone 6 — Advanced File Intelligence (2026-11-27)

- Added Tesseract OCR for images and scanned PDF pages, preserving page references and OCR confidence metadata where available.
- Added PDF table extraction metadata and CSV export using pdfplumber.
- Added legacy DOC/XLS/PPT conversion through LibreOffice headless in the isolated worker.
- Added TIFF support, extraction quality/method/duration metadata and conversation-wide attachment search.
- Added optional on-demand local SentenceTransformer hybrid ranking while retaining BM25 as default.
- Disabled image pixel transmission by default; enabled only by explicit server configuration plus organization external-AI consent, with EXIF-stripped re-encoding.
- Added OCR/table previews and legacy format support to the existing React attachment UI.
- See `docs/MILESTONE_6_REPORT.md` for verification and explicit limitations.

## [Milestone 7] — Multimodal AI, voice and file creation

### Added
- Conservative provider/model vision gating for image-bearing chat turns and authenticated multimodal capability discovery.
- Authenticated OpenAI transcription, MP3 TTS and image-generation endpoints, gated by external-AI policy, recorded organization consent, provider allow-list and configured/encrypted OpenAI keys.
- Browser MediaRecorder voice capture (60-second limit) with server transcription and editable transcript insertion; browser SpeechSynthesis playback controls with pause/resume/stop and speed.
- Authenticated generated-file records, private storage and downloads; TXT, Markdown, PDF, DOCX, XLSX, CSV, JSON and PPTX exports.
- Chat UI image generation and multi-format conversation export; additive migration `m7multimodal01`; `backend/scripts/verify_m7_multimodal_live.py`.

### Security
- Generated files use random storage names, restrictive filesystem permissions and owner/organization checks. CSV formula injection is neutralized and XLSX values are forced to literal text. Audio bytes and media content are excluded from audit metadata.

### Verification
- Focused real-file regression and Milestone 7 serializer/capability tests: 76 passed, 1 warning.
- Full PostgreSQL/backend suite, frontend suite, provider live calls and dependency audits remain BLOCKED in the current offline environment; see `MILESTONE_7_REPORT.md` and `ACCEPTANCE_MATRIX.md`.


## Milestone 8

- Hardened JWT validation with PyJWT, explicit algorithm, issuer, audience, expiry, and token-type claims.
- Removed Gemini API key query-string authentication in the one-shot adapter.
- Disabled production sample seeding and implicit admin bootstrap; added explicit bootstrap script.
- Added Redis-backed distributed rate-limit configuration and PostgreSQL advisory locks for conversation generation.
- Aligned unique constraint metadata names with existing Alembic migrations.

## Milestone 9 — final integration increment

- Added PostgreSQL-backed durable workflow worker and unified task centre API/UI.
- Added workflow dependency graph validation and ordering, execution bounds, and safer persisted error summaries.
- Added bounded async specialist execution and focused orchestration tests.
- Merged pre-existing Alembic migration heads without schema/data changes.
- See `MILESTONE_9_REPORT.md` for verification results and known gaps.
- Production configuration now rejects long template-placeholder secrets and generated administrator-password placeholders; `scripts/generate_env.py` creates a random one-time bootstrap password for the manual backend environment template.
