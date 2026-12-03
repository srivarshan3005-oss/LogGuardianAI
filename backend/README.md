# LogGuardian AI — Backend

A real, runnable FastAPI backend for LogGuardian AI: log ingestion, incident
clustering, AI-powered root cause analysis (via a provider-independent AI
layer — Claude/OpenAI/Gemini, with a deterministic offline fallback and a
data governance layer in front of every external call), a knowledge base,
reports, and a communication center. This is not a simulation — every
endpoint below was smoke-tested against a real running instance before being
shipped.

## What this is (and isn't)

- ✅ Real FastAPI server, real PostgreSQL database (the only database the running app uses — see `docs/POSTGRES_MIGRATION.md`), real JWT auth.
- ✅ Real calls to Claude/OpenAI/Gemini when their respective API keys are set — routed through a provider-independent abstraction layer (`app/ai/`), not hardcoded to one vendor. See `docs/AI_PROVIDER_GUIDE.md`.
- ✅ Graceful degradation: every AI-backed endpoint falls back to a deterministic heuristic engine if no provider is configured or every configured provider fails, so the whole product works end-to-end with zero external dependencies.
- ✅ AI Data Governance Layer: content classification, secret redaction before any external send, per-organization consent/provider allow-listing, and a full audit trail for every AI request. See `docs/AI_GOVERNANCE_GUIDE.md`.
- ✅ Rate limiting on login/register/forgot-password.
- ✅ Real, database-backed multi-user auth: registration, login, profile update, avatar upload, password change, and a mocked-email forgot/reset-password flow — every account is a normal hashed-password row in the `users` table, scoped to an organization.
- ⚠️ `.zip` uploads are accepted but **not extracted** — see "Known limitations" below.

## Quickstart (local)

```bash
cd logguardian-backend
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt   # dev.txt is only needed to run tests

cp .env.example .env
# Edit .env: set a real JWT_SECRET, a real DATABASE_URL pointing at a running
# PostgreSQL instance, and optionally an AI provider key (ANTHROPIC_API_KEY /
# OPENAI_API_KEY / GOOGLE_API_KEY)

alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Then open **http://localhost:8000/docs** for interactive Swagger docs, or
**http://localhost:8000/** for a basic liveness/status response.

On first startup the app auto-creates any missing tables, seeds a default
organization, an admin user, ~800 realistic sample log lines, and 5
historical knowledge base entries, so there's real data to explore
immediately (no manual seeding step needed) — this is in addition to, not a
replacement for, the Alembic migration you ran above.

## Quickstart (Docker)

```bash
cd logguardian-backend
cp .env.example .env   # edit as needed
docker compose up --build
```

The API will be on `http://localhost:8000`, with data persisted in a named
Docker volume across restarts.

## Authentication

```bash
# In development, explicitly initialize demo data first:
python scripts/seed_demo_data.py
curl -X POST http://localhost:8000/api/auth/login \
  -d "username=admin&password=$INITIAL_ADMIN_PASSWORD"
# -> {"access_token": "...", "token_type": "bearer"}
```

Use the token as `Authorization: Bearer <token>` on every other endpoint
(all routes except `/`, `/api/health`, `/docs` require it).

## API reference

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/login` | Get a JWT access token |
| POST | `/api/logs/upload/text` | Upload/parse pasted raw log text |
| POST | `/api/logs/upload/files` | Upload multiple `.log`/`.txt` files (`.zip` acknowledged, not extracted) |
| GET | `/api/logs/` | Advanced search — `query`, `level`, `service`, `date_from`, `date_to` |
| GET | `/api/incidents/` | List incidents, sorted by triage score |
| POST | `/api/incidents/rebuild` | Force-recompute incident clustering |
| GET | `/api/incidents/{id}` | Get one incident |
| GET | `/api/incidents/{id}/analysis` | AI root cause analysis (cached; `?refresh=true` to force a new AI call) |
| POST | `/api/incidents/{id}/runbook` | AI-generated troubleshooting runbook |
| GET | `/api/incidents/{id}/similar` | Similar past incidents from the knowledge base |
| POST | `/api/incidents/{id}/comms` | Generate a channel message — body: `{"channel": "slack", "enhance": false}` |
| POST | `/api/chat/` | AI incident copilot, grounded in real stored logs |
| GET | `/api/knowledge-base/` | Browse/search the knowledge base — `query`, `severity` |
| GET | `/api/knowledge-base/compare?ids=KB-1,KB-2` | Side-by-side incident comparison |
| GET | `/api/knowledge-base/confidence-trend` | Powers the AI Confidence Dashboard |
| GET | `/api/dashboard/stats` | Executive stats (crash probability, health, etc.) |
| GET | `/api/dashboard/trend/hourly` \| `/weekly` \| `/monthly` | Error/warning trends |
| GET | `/api/dashboard/analytics/top-root-causes` | Top recurring error signatures |
| GET | `/api/dashboard/analytics/most-failing-services` | Services ranked by error volume |
| GET | `/api/dashboard/analytics/incident-growth` | 14-day incident volume trend |
| GET | `/api/dashboard/analytics/recovery-time` | Simulated MTTR per incident |
| GET | `/api/reports/markdown` \| `/html` \| `/csv` | Report export — `?kind=incident\|executive\|technical` |
| GET | `/api/health` | Unauthenticated liveness check |
| GET | `/api/health/system` | Mocked CPU/memory/disk/latency + per-service status |

## Connecting the existing frontend

The `LogGuardianAI.jsx` artifact built earlier in this conversation is
designed to render standalone inside a Claude.ai chat — it calls the Claude
API directly from the browser and keeps all state in memory. That artifact
**cannot** reach `localhost:8000` from inside Claude.ai's sandboxed iframe
(outbound fetches there are restricted to `api.anthropic.com` only), so it
can't be wired to this backend while running inside the chat.

To actually connect them, the frontend needs to run as a real, separately
hosted app (e.g. a Vite + React project, built and deployed on its own —
Vercel, Netlify, your own server, etc.), not as a Claude.ai artifact. Once
it's running as a real deployed site, replace the frontend's local state and
direct-to-Claude `fetch` calls with calls to this API instead (JWT login,
then `Authorization: Bearer` on every request).

## Known limitations / next steps for production

- **`.zip` upload isn't extracted.** Add `zipfile`-based extraction in `app/routers/logs.py::upload_files` if needed.
- **Multi-tenant isolation is schema-ready but not yet enforced at the query layer.** Every row is correctly tagged with `organization_id`, but queries don't yet filter by it — full enforcement (RBAC, per-request org scoping) is planned for a later hardening phase, see `docs/CHANGELOG.md`.
- **OpenAI and Gemini adapters are implemented and unit-tested but not verified against live vendor APIs** in every environment — see `docs/AI_PROVIDER_GUIDE.md`.
- **No pagination** on list endpoints beyond simple `limit` params — add cursor/offset pagination for large datasets.
- **No structured logging framework wired up yet** — currently relies on Uvicorn's default logs; add `structlog` or similar for real observability.
- **Dashboard's `resolved` incident count is a fixed ratio, not derived from real state** — `Incident.status` exists but nothing currently transitions an incident to `"resolved"`; a real resolution workflow is a separate feature, not yet built.
