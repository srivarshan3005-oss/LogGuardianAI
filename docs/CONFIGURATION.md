# Configuration Guide

All settings live in `backend/.env` (see `backend/.env.example`), loaded via
`app/config.py` (`pydantic-settings`).

## Core

| Setting | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg2://postgres:logguardian_dev@localhost:5432/logguardian` | The only database the app reads/writes. |
| `DATABASE_URL_SQLITE_BACKUP` | `sqlite:///./logguardian.db` | Never written to by the running app — only read by `scripts/migrate_sqlite_to_postgres.py`. |
| `ENVIRONMENT` | `development` | Set to `production` to enforce the JWT secret check at startup. |

## Auth

| Setting | Default | Notes |
|---|---|---|
| `JWT_SECRET` | insecure placeholder | **Must** be changed before any non-local deployment; app refuses to start in `production` with the default. |
| `JWT_EXPIRE_MINUTES` | 720 (12h) | Access token lifetime. |

## Rate limiting (new in Phase 1)

| Setting | Default |
|---|---|
| `RATE_LIMIT_ENABLED` | `true` |
| `RATE_LIMIT_LOGIN` | `10/minute` |
| `RATE_LIMIT_REGISTER` | `5/minute` |
| `RATE_LIMIT_FORGOT_PASSWORD` | `5/minute` |

Format is slowapi's `<count>/<period>` syntax (`minute`, `hour`, `day`).

## Initial admin bootstrap

| Setting | Default |
|---|---|
| `INITIAL_ADMIN_USERNAME` | `admin` |
| `INITIAL_ADMIN_PASSWORD` | `changeme123` |
| `DEFAULT_ORGANIZATION_SLUG` | `default` |
| `DEFAULT_ORGANIZATION_NAME` | `Default Organization` |

Change the password before any non-local deployment. The admin account is
only created once, on first boot with an empty `users` table.

## AI providers (new in Phase 1)

| Setting | Default | Notes |
|---|---|---|
| `AI_PROVIDER_DEFAULT` | `claude` | Informational; actual order comes from `AI_PROVIDER_FALLBACK_ORDER`. |
| `AI_PROVIDER_FALLBACK_ORDER` | `["claude","openai","gemini","heuristic"]` | Order providers are tried in. |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_MODEL` | unset / `claude-sonnet-5` | |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | unset / `gpt-5` | |
| `GOOGLE_API_KEY` / `GOOGLE_MODEL` | unset / `gemini-2.5-pro` | |

Any subset of keys can be set — see `docs/AI_PROVIDER_GUIDE.md`.

## AI Data Governance (new in Phase 1)

| Setting | Default | Notes |
|---|---|---|
| `ALLOW_EXTERNAL_AI_DEFAULT` | `true` | App-wide default; individual orgs can restrict further (never loosen) via `PATCH /api/settings/ai-governance`. |
| `AI_REDACTION_ENABLED` | `true` | Whether the redactor runs before any external send. |

See `docs/AI_GOVERNANCE_GUIDE.md` for per-organization overrides.

## CORS

| Setting | Default |
|---|---|
| `CORS_ORIGINS` | `["http://localhost:5173","http://localhost:3000"]` |

## Generating a secure JWT secret

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```
