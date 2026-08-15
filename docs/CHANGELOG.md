# Changelog

All notable changes to LogGuardian AI are documented here.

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
