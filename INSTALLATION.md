# Installation (Milestone 10)

## Recommended local setup
1. Install Docker Desktop/Engine and Compose v2, or install Python 3.12+, Node.js 20+, and PostgreSQL 16+.
2. Extract the release archive into a clean folder.
3. Copy `.env.example` to `.env` (or run `python scripts/generate_env.py` to create randomized development secrets).
4. Set `POSTGRES_PASSWORD`, `JWT_SECRET`, `AI_KEY_ENCRYPTION_SECRET`, `REDIS_PASSWORD`, and trusted `CORS_ORIGINS` before production use. Do not commit `.env`.
5. Run `docker compose up --build -d`; then check `docker compose ps` and `curl http://localhost:8000/api/health/ready`.
6. Follow `docs/DEPLOYMENT.md` for first administrator bootstrapping.

Local AI is optional; see `docs/AI_PROVIDERS.md` and the `local-ai` profile. Production requires PostgreSQL and shared Redis; secrets must be unique.


## Optional: signed plugin runtime (off by default)

The plugin runtime (`/api/v1/plugin-runtime`) is disabled unless configured. It needs Linux (x86_64, Python 3.12, namespaces).
1. Generate keys and a trust store with the plugin CLI (see `PLUGIN_SIGNING_AND_REVOCATION.md`).
2. Set `LG_PLUGIN_RUNTIME_ENABLED=true`, `LG_PLUGIN_TRUST_STORE=...`, `LG_PLUGIN_REVOCATIONS=...` (see `.env.example`).
3. Verify the host: `cd backend && python scripts/verify_plugin_runtime.py` (needs only the standard library + `cryptography`).
   If the isolation self-test fails the runtime reports BLOCKED and never runs plugins. Details: `PLUGIN_RUNTIME_ARCHITECTURE.md`.
