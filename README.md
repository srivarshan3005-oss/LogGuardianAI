# LogGuardian AI

**Universal AI assistant and incident-response platform — free-first, local-first, extensible.**

LogGuardianAI combines a FastAPI backend, PostgreSQL, a React/Vite frontend, provider adapters, governance/audit controls, document intelligence, research and coding workflows, and an early declarative plugin catalogue.

## Current verification status — read before deployment

**Verified to the extent the build environment allowed; not certified for production.** Measured on Ubuntu 24.04 with a real PostgreSQL 16, a real Ollama binary, a real Firefox, and PowerShell 7 on Linux:
backend 1468 tests passed (0 failed, 0 skipped with the hard-fail flags on), frontend 501 tests passed, lint 0/0, production build OK, a real-browser end-to-end run (51 steps passed), `npm audit` and `pip-audit` report no known vulnerabilities.

**Not verified** (environmental limits): Windows 11 / Windows PowerShell 5.1, Docker-based project execution, live external AI providers and live web search, quality/latency of real language models (only a random-weight protocol-test model was available offline),
OCR quality on real documents, real microphone/audio playback, light-theme colour contrast, keyboard/screen-reader accessibility.

Read `REQUIREMENTS_MATRIX.md` (per-requirement status: PASSED / FAILED / BLOCKED / NOT VERIFIED / NOT IMPLEMENTED), `ULTIMATE_STATUS_REPORT.md`, and `docs/ACCESSIBILITY.md`.
To verify on your own machine: `.\check-environment.ps1`, `.\setup.ps1 -Dev [-WithVoice] [-WithSiteBuilder]`, `.\verify-project.ps1` (writes `reports\verification-report.md`).

PostgreSQL is required; there is no SQLite/in-memory application fallback. Docker is optional. Everything is free/open-source and local-first: no paid API or subscription is required; external AI providers are optional and disabled by default.

### Optional local capabilities
| Capability | Install | Doc |
|---|---|---|
| Local AI chat (Ollama) | install Ollama, `ollama pull llama3.2`, `OLLAMA_ENABLED=true` | `docs/AI_PROVIDERS.md`, `docs/LIVE_OLLAMA_TESTING.md` |
| Offline voice (Whisper + Piper) | `.\setup.ps1 -WithVoice` | `docs/LOCAL_VOICE.md` |
| Website Builder real build (Vite + React) | `.\setup.ps1 -WithSiteBuilder` | `docs/WEBSITE_BUILDER.md` |
| Data analysis AI explanation | any configured provider (local recommended) | `docs/DATA_ANALYSIS.md` |

## AI Assistant (universal chat) — Milestone 1

A ChatGPT-style assistant at **/assistant** (sidebar → *AI Assistant*): streaming
answers, conversation history/search/folders, edit/regenerate/stop, Markdown and
code blocks, and a provider/model picker. It works with **free local models via
Ollama** or with your own Claude / OpenAI / Gemini / OpenAI-compatible keys.

* Setup, costs and limits: [docs/AI_PROVIDERS.md](docs/AI_PROVIDERS.md)
* Architecture & API: [docs/UNIVERSAL_CHAT.md](docs/UNIVERSAL_CHAT.md)
* What is and isn't done: [docs/ACCEPTANCE_MATRIX.md](docs/ACCEPTANCE_MATRIX.md), [docs/MILESTONE_1_REPORT.md](docs/MILESTONE_1_REPORT.md)

**Files (Milestone 2):** attach PDF, Word, Excel, PowerPoint, CSV, ZIP projects, code and
images (drag-and-drop or the paperclip) and ask about them — see
[docs/FILE_INTELLIGENCE.md](docs/FILE_INTELLIGENCE.md). Files are parsed in an isolated process;
scanned PDFs and images are read with local OCR when Tesseract is installed (see [docs/OCR_SETUP.md](docs/OCR_SETUP.md)); sending image pixels to a model additionally depends on privacy settings and the selected model supporting vision.

**Current limits:** feature coverage varies by milestone and provider. Some AI capabilities require a configured provider; local models require suitable hardware. Catalogue entries in the plugin marketplace are descriptive metadata only: they cannot be installed or executed. Real plugins are signed `.lgpkg` packages handled by the optional, off-by-default signed-package runtime, which verifies them and runs them only inside a verified isolation sandbox (otherwise execution is BLOCKED). Consult the milestone acceptance reports rather than assuming every advertised area is production-ready.

## Project structure

```
LogGuardianAI/
├── backend/              FastAPI application (see backend/README.md for API details)
│   ├── app/
│   │   ├── main.py       App entrypoint, router wiring, CORS, startup seeding
│   │   ├── config.py     Environment-driven settings
│   │   ├── database.py   SQLAlchemy engine/session
│   │   ├── models.py     ORM models (logs, incidents, analysis cache, knowledge base)
│   │   ├── schemas.py    Pydantic request/response schemas
│   │   ├── security.py   JWT auth, refresh tokens, role-based access
│   │   ├── routers/      One file per feature area (auth, logs, incidents, analysis, chat, knowledge_base, reports, comms, dashboard, health)
│   │   └── services/     Business logic (log parsing, incident clustering, heuristics, AI calls, similarity, comms templates, seed data)
│   ├── requirements.txt
│   ├── Dockerfile
│   └── .env.example
├── frontend/             React 19 + Vite application
│   └── src/
│       ├── api/          Axios instance + interceptors (JWT attach, refresh-on-401, retry)
│       ├── services/     One file per backend feature area (thin wrappers over the API)
│       ├── context/      Auth, Theme, Preferences, Notification, Toast contexts
│       ├── hooks/        useAuth, useApi (loading/error/retry), useNotifications
│       ├── components/   Shared UI primitives (Card, Badge, StatCard, Sidebar, Header, ProtectedRoute, ...)
│       ├── layouts/      DashboardLayout (sidebar+header+outlet), AuthLayout
│       ├── pages/        One page per route (Dashboard, Upload, Analysis, Chat, Timeline, Heatmap, Knowledge Base, Reports, Comms, System Health, Architecture, About, Team, Settings, Login, Home, 404)
│       └── utils/        Constants (nav, colors, categories) and formatters
├── docker-compose.yml        Production (nginx-served frontend build + backend)
├── docker-compose.dev.yml    Dev mode (hot reload on both services, starts Postgres too)
├── start.sh / start.bat      One-command dev startup, no Docker required
├── scripts/
│   ├── generate_env.py       Creates .env files with real random secrets (no manual edits needed)
│   └── wait_for_postgres.py  Fails fast with a clear message if Postgres isn't reachable
├── .env.example
├── .gitignore
└── LICENSE
```

---

## Quickstart — no Docker (recommended for first run)

**Prerequisites:** Python 3.12+, Node.js 20+, and a reachable PostgreSQL
server (local install, or run one in Docker — see below).

Don't have Postgres running yet? Easiest option:
```bash
docker run -d --name logguardian-postgres -p 5432:5432 \
  -e POSTGRES_PASSWORD=logguardian_dev -e POSTGRES_DB=logguardian \
  postgres:16-alpine
```

Then:
```bash
git clone <this-repo> LogGuardianAI
cd LogGuardianAI
./start.sh        # macOS/Linux
# or
start.bat         # Windows
```

This will: generate `.env` files (root, `backend/`, `frontend/`) from their
`.env.example` templates with fresh random secrets (skipped if a `.env`
already exists), check that Postgres is reachable and fail fast with a clear
message if it isn't, create a Python venv, install backend deps, start the
backend on `http://localhost:8000`, install frontend deps, and start the
Vite dev server on `http://localhost:5173`.

Development sample data is not seeded automatically by default. To explicitly
initialize the demo dataset (including the development admin), run
`cd backend && python scripts/seed_demo_data.py` after configuring the
development database. Production never seeds demo records or creates an
administrator implicitly; use the protected bootstrap procedure in
`docs/DEPLOYMENT.md`.

### Manual setup (equivalent to what the scripts do)

**Backend** (with Postgres already running — see prerequisites above):
```bash
cd backend
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env           # then set real JWT_SECRET / AI_KEY_ENCRYPTION_SECRET,
                                # optionally ANTHROPIC_API_KEY — or just run
                                # `python3 ../scripts/generate_env.py` instead of this
                                # line to generate real secrets automatically
uvicorn app.main:app --reload --port 8000
```

**Frontend** (in a second terminal):
```bash
cd frontend
npm install
cp .env.example .env           # VITE_API_URL=http://localhost:8000/api
npm run dev
```

Open `http://localhost:5173`.

---

## Quickstart — Docker

The production `docker-compose.yml` deliberately **refuses to start** if
`JWT_SECRET`/`AI_KEY_ENCRYPTION_SECRET` are left at their documented-insecure
defaults (see `app/main.py`'s startup check) — so generate real ones first:

```bash
python3 scripts/generate_env.py   # creates root .env with random secrets
docker compose up --build
```

Frontend on `http://localhost:3000`, backend on `http://localhost:8000`.

For hot-reload development instead — this one starts its own Postgres
automatically and doesn't require the step above, since it doesn't run in
`production` mode:
```bash
docker compose -f docker-compose.dev.yml up --build
```
Frontend on `http://localhost:5173`, backend on `http://localhost:8000` with
`--reload`.

---

## Environment variables

| Variable | Where | Purpose |
|---|---|---|
| `DATABASE_URL` | backend | SQLAlchemy connection string — PostgreSQL only (uses native `JSONB` columns; SQLite is no longer supported by the running app, see `docs/POSTGRES_MIGRATION.md`) |
| `JWT_SECRET` | backend | Signing secret for access/refresh tokens — **change this** before any real deployment |
| `JWT_EXPIRE_MINUTES` | backend | Access token lifetime (default 12h) |
| `INITIAL_ADMIN_USERNAME` / `INITIAL_ADMIN_PASSWORD` | backend | Credentials for the first admin. `setup.ps1` creates that admin through the protected `backend/scripts/bootstrap_admin.py` (password passed via process environment, never printed). The app itself only creates an admin implicitly in development with `SEED_DEMO_DATA_ON_STARTUP=true`. Unused after the first user exists |
| `ANTHROPIC_API_KEY` | backend | Enables real Claude API calls for analysis/chat/runbooks/comms polish. Leave blank to run entirely on the deterministic heuristic engine |
| `ANTHROPIC_MODEL` | backend | Which Claude model to call (default `claude-sonnet-5`) |
| `VITE_API_URL` | frontend | Base URL the browser uses to reach the backend — **must** be reachable from the browser, not just from inside a Docker network |

---

## API documentation

Once the backend is running, full interactive Swagger docs are at
**http://localhost:8000/docs** (or ReDoc at `/redoc`). See
`backend/README.md` for the full endpoint reference table, including:

- Auth: `/api/auth/register`, `/api/auth/login`, `/api/auth/refresh`, `/api/auth/me` (get/update), `/api/auth/avatar`, `/api/auth/change-password`, `/api/auth/forgot-password`, `/api/auth/reset-password`
- Logs: upload (text/files, `.log`/`.txt`/`.json`), advanced search
- Incidents: list, rebuild (admin-only), get one
- AI: root cause analysis, runbook generation, similar incidents, chat
- Knowledge base: browse/search, compare, confidence trend
- Reports: markdown/html/csv export
- Communication center: Email/Slack/Teams/Discord/GitHub/Jira, with AI polish
- Dashboard/analytics: stats, hourly/weekly/monthly trends, top root causes, most-failing services, incident growth, recovery time
- System health: liveness + mocked live metrics

---

## Security notes

- **JWT auth** with short-lived access tokens (12h) + longer-lived refresh tokens (7d); the frontend's axios interceptor automatically exchanges an expired access token for a new one via the refresh token before forcing a logout.
- **Role-based access**: every user has a `role` column (`admin` or `user`) in the database, carried in their JWT; the `/api/incidents/rebuild` endpoint requires `admin` as a working example of RBAC — extend this pattern to other sensitive endpoints as needed.
- **Password hashing** via bcrypt (through passlib) for every account, with a shared strength rule (8+ chars, upper/lower/digit) enforced on register, change-password, and reset-password.
- **CORS** is restricted to the origins listed in `backend/app/config.py` (`cors_origins`) — update this for your real frontend domain in production.
- **Password reset** uses a random, hashed, 30-minute, one-time-use token. No email server is configured in this project — in non-production environments the reset link is returned directly in the API response (clearly labeled); wire up a real email provider before shipping this publicly.
- Every account — including the bootstrap admin — is a normal row in the `users` table. There is no hardcoded or demo login left in the codebase.

---

## Deployment guide (high level)

1. **Backend**: deploy the FastAPI app (e.g. Render, Railway, Fly.io, a VPS with the provided Dockerfile) behind HTTPS, pointed at a real PostgreSQL instance (see `docs/CONFIGURATION.md`). The Dockerfile runs `alembic upgrade head` automatically on start. Set a strong, random `JWT_SECRET`. Set `ANTHROPIC_API_KEY`/`OPENAI_API_KEY`/`GOOGLE_API_KEY` if you want real AI responses (any subset — the app works with zero keys via the heuristic fallback).
2. **Frontend**: build with `npm run build` (or the provided Dockerfile) and deploy the static `dist/` output to any static host (Vercel, Netlify, S3+CloudFront, or the nginx container here). Set `VITE_API_URL` at build time to your deployed backend's public URL.
3. Update `cors_origins` in the backend config to include your deployed frontend's real domain.
4. Set a real `INITIAL_ADMIN_PASSWORD` (or just register your own account after deploying and treat the bootstrap admin as disposable) and wire up a real email provider for the forgot-password flow before relying on it publicly.

---

## Troubleshooting

- **Frontend shows network errors / can't log in**: confirm the backend is actually running and `VITE_API_URL` in `frontend/.env` points to it (including the `/api` suffix), and that it's a URL your *browser* can reach — not a Docker-internal hostname.
- **`bcrypt` / `passlib` import errors on backend install**: this project pins `bcrypt==4.0.1` specifically because newer `bcrypt` releases removed an attribute `passlib` 1.7.4 depends on. If you see a bcrypt-related crash, run `pip install "bcrypt==4.0.1"` again after `pip install -r requirements.txt`.
- **AI features return heuristic answers instead of Claude responses**: this is by design when `ANTHROPIC_API_KEY` is unset or the call fails — check the backend logs for the actual error, and confirm the key is set in `backend/.env`.
- **CORS errors in the browser console**: add your frontend's actual origin to `cors_origins` in `backend/app/config.py`.
- **Postgres connection errors on startup**: confirm `DATABASE_URL` points at a real, running PostgreSQL instance and the credentials/database name match — there is no SQLite/in-memory fallback. Run `python3 scripts/wait_for_postgres.py` for a clear pass/fail check, or see `docs/CONFIGURATION.md` and `docs/POSTGRES_MIGRATION.md`.
- **`docker compose up` exits immediately with a `RuntimeError` about insecure secrets**: expected — the production compose file refuses to boot on default secrets. Run `python3 scripts/generate_env.py` first, which writes a root `.env` with real random `JWT_SECRET`/`AI_KEY_ENCRYPTION_SECRET` values that compose will pick up automatically.

---

## Screenshots

*(Add screenshots of the Dashboard, AI Analysis, Knowledge Base, and Reports
pages here once you have the app running locally.)*

---

## License

MIT — see [LICENSE](./LICENSE).

### Milestone 3 checkpoint: assistant tools and web search

The current checkpoint adds an authenticated read-only tool API and optional SearXNG/Brave/Tavily web-search endpoint. Configure a provider in `backend/.env` using the variables in `backend/.env.example`. This is not yet the full Milestone 3 research workflow: tool calls are not connected to model streaming, page URLs are not fetched, and search-provider result URLs are not verified page citations. See `docs/MILESTONE_3_REPORT.md` before enabling this outside a development environment.


## Coding projects (Milestone 4 initial integration)

The existing authenticated application now includes **Coding projects** for ZIP import, static project indexing, findings, Docker-only allowlisted checks, patch proposal/decision APIs and checkpoint history. See `docs/MILESTONE_4_REPORT.md` and `docs/ACCEPTANCE_MATRIX.md` for the exact implemented scope and outstanding acceptance items. Docker is mandatory; if unavailable, code execution is refused (there is no host fallback). Setup and Windows Docker Desktop guidance: `docs/CONFIGURATION.md` and `docs/SANDBOX_SECURITY.md`.

## Milestone 5: conversation intelligence and personal memory

The current Milestone 5 integration adds source-attributed extractive summaries for long universal-chat conversations, opt-in user-scoped saved memory, and persisted user preferences. Memory is disabled by default and must be enabled in **Settings → Cross-conversation memory** before adding notes. Saved memories are manually curated; secrets and credential-like strings are rejected. See `docs/MILESTONE_5_REPORT.md`, `docs/ACCEPTANCE_MATRIX.md`, and `docs/CONFIGURATION.md` for verified scope and limitations.

## Advanced document intelligence (Milestone 6)

The existing attachment pipeline now supports OCR for scanned PDF pages and images when Tesseract is installed, legacy `.doc/.xls/.ppt` conversion when LibreOffice is installed, PDF table extraction and CSV export, TIFF uploads, and conversation-wide attachment search. BM25 remains the default retrieval mode; optional local semantic ranking requires a pre-downloaded SentenceTransformer model configured with `LOCAL_EMBEDDING_MODEL_PATH`.

For setup, Windows installation notes, OCR limitations and privacy controls, see [`docs/OCR_SETUP.md`](docs/OCR_SETUP.md), [`docs/FILE_INTELLIGENCE_MILESTONE6.md`](docs/FILE_INTELLIGENCE_MILESTONE6.md) and [`docs/MILESTONE_6_REPORT.md`](docs/MILESTONE_6_REPORT.md). Image pixel transmission is disabled by default and is not visually redacted even when explicitly enabled.

## Milestone 7 — Multimodal assistant

The chat now supports the existing image attachment pipeline with conservative model-specific vision gating, browser microphone recording with editable external transcription, browser-native speech playback, explicit OpenAI image generation, and authenticated multi-format conversation exports. External media APIs require organization external-AI consent and may incur charges. Image pixels additionally require `IMAGE_EXTERNAL_AI_ENABLED=true`; EXIF stripping is not visual redaction. See [`docs/MULTIMODAL_AI.md`](docs/MULTIMODAL_AI.md), [`docs/MILESTONE_7_REPORT.md`](docs/MILESTONE_7_REPORT.md), and [`docs/ACCEPTANCE_MATRIX.md`](docs/ACCEPTANCE_MATRIX.md).


## Milestone 8 production security notes

Production startup no longer creates tables or inserts demo records. Apply Alembic migrations first, configure strong `JWT_SECRET` and `AI_KEY_ENCRYPTION_SECRET` values (at least 32 characters), and configure shared Redis through `RATE_LIMIT_STORAGE_URL`. Create the first administrator explicitly with `backend/scripts/bootstrap_admin.py`; the password is read from `ADMIN_BOOTSTRAP_PASSWORD` and is never printed. See `docs/DEPLOYMENT.md` and `docs/SECURITY.md`.

## Milestone 9 final integration additions

- Workflow definitions now support validated `depends_on` edges, stable dependency ordering, bounded retries and step timeouts. The editor exposes dependency selection; arbitrary client code is never executed.
- Production workflow runs are persisted before execution and consumed by the separate PostgreSQL-backed worker. Start it with `python -m app.worker` (Docker Compose includes a `worker` service). Development/test mode retains its local in-process execution path.
- The Task Centre is available at `/tasks` and lists only the signed-in user's persisted workflow and agent runs.
- See `docs/MILESTONE_9_REPORT.md`, `docs/AGENT_ORCHESTRATION.md`, `docs/WORKFLOW_BUILDER.md`, `docs/BACKGROUND_TASKS.md`, and `docs/ZERO_COST_AUDIT.md` for implemented scope and explicit limitations.

**Release note:** This milestone archive is an integration increment, not a production-readiness certification. PostgreSQL multi-worker verification, complete frontend checks, dependency audits, live-provider tests, and several M8/M9 features remain blocked or unimplemented as detailed in `docs/ACCEPTANCE_MATRIX.md`.

## Plugin marketplace (web UI at `/marketplace`)

Browse the metadata-only catalogue, inspect signed packages, request/approve installs, and manage installed plugins (configure, enable/disable,
update, roll back, uninstall, versions, logs, audit). Role-based: members inspect and request, administrators approve (never their own request)
and manage. Everything talks to the real backend; the UI never reports success unless the server confirms it. See `MARKETPLACE_GUIDE.md`,
`STEP3_TEST_REPORT.md` and `STEP3_ACCEPTANCE_MATRIX.md`. Install/inspect needs the runtime below; without it the UI shows "Plugin runtime BLOCKED". Verify the whole flow on a real backend with `scripts/live_marketplace_check.sh`.

## Signed plugin runtime (optional, off by default)

Executable plugins are signed packages that run only inside a verified Linux-namespace + seccomp sandbox; if the isolation self-test
fails on a host, execution is BLOCKED. See `PLUGIN_RUNTIME_ARCHITECTURE.md` (what is and is not enforced), `PLUGIN_SIGNING_AND_REVOCATION.md`
and `PLUGIN_RUNTIME_TEST_REPORT.md`. Verify a host with `cd backend && python scripts/verify_plugin_runtime.py`.


## Step 4 — Plugin Developer SDK and Agent Integration

Step 4 adds the human-governed Agent Tool Gateway, server-issued agent principals, organization-scoped tool registration/discovery, exact-input approvals, the Python SDK, `lint-v2` and `agent-test` CLI commands, workflow/multi-agent adapters, and the administrator Agent Tools page.

Start with:
- `STEP4_ACCEPTANCE_MATRIX.md`
- `STEP4_TEST_REPORT.md`
- `STEP4_KNOWN_LIMITATIONS.md`
- `docs/STEP4_AGENT_TOOL_GATEWAY.md`
- `docs/STEP4_WINDOWS_SETUP.md`

The Step 4 archive is not production-certified until the outstanding PostgreSQL, frontend, dependency-audit and real sandbox checks in the test report have passed.
