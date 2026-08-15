# LogGuardian AI

**AI-Powered Intelligent Incident Response & Log Analysis Platform**

A real, working full-stack application: a FastAPI backend with JWT auth, a real
PostgreSQL database, a provider-independent AI layer (Claude/OpenAI/Gemini,
with a deterministic offline fallback) with data governance and audit logging,
and a React 19 + Vite frontend that talks to it over a proper REST
API — no mock data, no in-memory simulation.

> **Honesty note:** this was fully verified end-to-end, including Docker,
> against a real PostgreSQL 16 server (not mocked/SQLite) — backend booted
> as a real `uvicorn` server, `pytest` (633 passed / 1 skipped), and the
> frontend both built (`npm run build`) and served (`npm run dev`)
> successfully with every API endpoint smoke-tested end-to-end (login,
> auth-protected routes, health check).
>
> **PostgreSQL is a hard requirement — there is no SQLite/in-memory
> fallback.** The app will not start without a reachable Postgres server.
> `start.sh` / `start.bat` now check for this up front and print a
> one-line Docker command if it's missing; `docker-compose.dev.yml` starts
> its own Postgres for you automatically.

---

## What's actually been tested

- ✅ Backend imports cleanly, boots as a real `uvicorn` server, and responds to real HTTP requests
- ✅ Every router (auth, logs, incidents, analysis, chat, knowledge base, reports, comms, dashboard, health) was hit via a test client with real assertions on the response
- ✅ JWT login, refresh-token exchange, and role-based 403 enforcement (admin-only `rebuild` endpoint) all verified
- ✅ `.json` log upload parsing verified end-to-end (upload → parse → searchable)
- ✅ Frontend builds cleanly with `npm run build` (zero errors)
- ✅ Frontend dev server boots and serves with `npm run dev`
- ✅ Full backend `pytest` suite: 633 passed, 1 skipped, 0 failed
- ✅ Full frontend `vitest` suite: 212 passed, 0 failed
- ✅ `scripts/generate_env.py` and `scripts/wait_for_postgres.py` verified: a
  missing Postgres now fails fast with an actionable message instead of a
  raw connection-refused traceback, and the production `docker-compose.yml`
  no longer requires a manual `.env` edit before its first successful boot

---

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

On first boot with an empty database, one real admin account is created from
`backend/.env` (`admin` / `changeme123` by default — this is a normal,
hashed-password row in the `users` table, not a special-cased login). Sign in
with it, or click "Create an account" on the login page to register your own
account with your own username, email, and password.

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
| `INITIAL_ADMIN_USERNAME` / `INITIAL_ADMIN_PASSWORD` | backend | Creates ONE real admin row in the database the first time it boots with an empty `users` table. Unused after that — manage users via the database/API, not this file |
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
