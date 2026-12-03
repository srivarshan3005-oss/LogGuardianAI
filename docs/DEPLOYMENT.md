# Production deployment

1. Run `python scripts/generate_env.py` to create local environment files with random database, Redis, JWT, and encryption secrets. Review the generated root `.env`; set `CORS_ORIGINS` to the exact production HTTPS frontend origins and adjust `VITE_API_URL`. Generate secrets with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
2. Set `ENVIRONMENT=production`, `JWT_SECRET`, `AI_KEY_ENCRYPTION_SECRET`, `REDIS_PASSWORD`, and `RATE_LIMIT_STORAGE_URL=redis://:YOUR_REDIS_PASSWORD@redis:6379/0`. Configure `POSTGRES_PASSWORD`. Never commit `.env`.
3. Build and start PostgreSQL and Redis, then run Alembic once: `docker compose run --rm backend alembic upgrade head`. The backend container does not automatically run migrations, avoiding concurrent migration attempts when multiple replicas start. The bundled deployment disables the in-process workflow and infrastructure schedulers in production; deploy a separately coordinated single worker before enabling them.
4. Bootstrap the initial admin from a protected operator shell: `cd backend`; set `ADMIN_BOOTSTRAP_PASSWORD` in the process environment; run `python scripts/bootstrap_admin.py`. Do not pass the password on the command line.
5. Start the stack with `docker compose up -d --build`. Place it behind an HTTPS reverse proxy and restrict `CORS_ORIGINS` to exact trusted origins.

The production compose file does not publish PostgreSQL or Redis ports. Persistent volumes hold PostgreSQL data, Redis append-only data, and uploads. For multi-replica backend deployment, use the same Redis and PostgreSQL services. Add platform-specific CPU/memory limits and network policies before public exposure.

Do not run demo seeding in production. Development uses `Base.metadata.create_all`; demo data is an explicit operation: `python scripts/seed_demo_data.py` (or set `SEED_DEMO_DATA_ON_STARTUP=true` only in development/test). production uses Alembic only.

## Milestone 9 worker deployment

The production Compose file includes `worker`, which runs `python -m app.worker` against the shared PostgreSQL database. The API commits pending `workflow_runs`; the worker claims them with PostgreSQL `SKIP LOCKED`. Deploy PostgreSQL and Redis healthy before API/worker startup. Keep the worker service supervised and inspect its logs for run IDs and failure summaries. Do not scale scheduler loops horizontally: distributed scheduler leader election is not included. The worker currently handles workflow runs only; agent runs remain request-bound.
