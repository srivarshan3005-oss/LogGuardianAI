# Troubleshooting
- Docker/Compose missing: install Docker Engine/Desktop with Compose v2 and retry.
- Postgres unhealthy: `docker compose logs postgres`; check disk and credentials.
- Redis unhealthy: `docker compose logs redis`; verify configured password and health command.
- Backend unhealthy: `docker compose logs backend`; confirm required secrets, DB URL, Redis URL, CORS JSON and migrations.
- Frontend can't reach API: ensure `VITE_API_URL` is browser-accessible and matches the deployment URL; rebuild frontend after changes.
- AI provider not configured: expected fallback may remain available; check provider status and user key policy.
- Backup restore errors: restore to disposable DB, confirm compatible PostgreSQL major version and permissions; never experiment against production.
- Collect request IDs from server logs when reporting errors; redact credentials, tokens, private log contents and personal data.
