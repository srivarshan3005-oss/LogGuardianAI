# Configuration Guide

All settings live in `backend/.env` (see `backend/.env.example`), loaded via
`app/config.py` (`pydantic-settings`).

## Core

| Setting | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg2://postgres:logguardian_dev@localhost:5432/logguardian` | The only database the app reads/writes. |
| `DATABASE_URL_SQLITE_BACKUP` | `sqlite:///./logguardian.db` | Never written to by the running app — only read by `scripts/migrate_sqlite_to_postgres.py`. |
| `ENVIRONMENT` | `development` | Set to `production` to enforce strong secrets, HS256, and shared Redis requirements. |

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
`RATE_LIMIT_STORAGE_URL` selects shared Redis in production. Without it,
development uses per-process memory storage and is not globally enforced.

## Initial admin bootstrap

| Setting | Default |
|---|---|
| `INITIAL_ADMIN_USERNAME` | `admin` |
| `INITIAL_ADMIN_PASSWORD` | development-only `changeme123` |
| `SEED_DEMO_DATA_ON_STARTUP` | `false` |
| `DEFAULT_ORGANIZATION_SLUG` | `default` |
| `DEFAULT_ORGANIZATION_NAME` | `Default Organization` |

Demo initialization is explicit in development: `python scripts/seed_demo_data.py`.
Production never auto-creates an administrator; run `scripts/bootstrap_admin.py`
with `ADMIN_BOOTSTRAP_PASSWORD` set in the protected process environment.


## AI providers (new in Phase 1)

| Setting | Default | Notes |
|---|---|---|
| `AI_PROVIDER_DEFAULT` | `claude` | Informational; actual order comes from `AI_PROVIDER_FALLBACK_ORDER`. |
| `AI_PROVIDER_FALLBACK_ORDER` | `["claude","openai","gemini","heuristic"]` | Order providers are tried in. |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_MODEL` | unset / `claude-sonnet-5` | |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | unset / `gpt-5` | |
| `GOOGLE_API_KEY` / `GOOGLE_MODEL` | unset / `gemini-2.5-pro` | |

Any subset of keys can be set — see `docs/AI_PROVIDER_GUIDE.md`.

## Universal chat (new in Milestone 1)

Details and cost classes: `docs/AI_PROVIDERS.md`. Architecture/API: `docs/UNIVERSAL_CHAT.md`.

| Setting | Default | Notes |
|---|---|---|
| `OLLAMA_ENABLED` | `false` | Set `true` to use a local Ollama server (free, needs your hardware). Local provider: works even when external AI is disabled. |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | `http://localhost:11434` / `llama3.2` | Model must be pulled first (`ollama pull`). |
| `OPENAI_COMPATIBLE_BASE_URL` | unset | Include the `/v1` prefix. Operator config only — never user input. |
| `OPENAI_COMPATIBLE_MODEL` | unset | Required together with the base URL. |
| `OPENAI_COMPATIBLE_API_KEY` | unset | Optional (local servers often need none). |
| `OPENAI_COMPATIBLE_LABEL` | `OpenAI-compatible` | Name shown in the UI. |
| `OPENAI_COMPATIBLE_IS_LOCAL` | `false` | `true` ONLY if you control the machine: it then bypasses the "no external AI" policy. |
| `AI_CHAT_PROVIDER_ORDER` | `["ollama","claude","openai","gemini","openai_compatible"]` | Order for the "Auto" provider choice. |
| `CHAT_MAX_CONTEXT_TOKENS` | `24000` | Estimated (chars÷4) history budget; oldest messages dropped beyond it. |
| `CHAT_MAX_OUTPUT_TOKENS` | `4096` | |
| `CHAT_MAX_MESSAGE_CHARS` | `32000` | Per user message. |
| `CHAT_MAX_RETRIES` | `2` | Per provider, before the first token only. |
| `CHAT_RETRY_AFTER_CAP_SECONDS` | `8` | Longer `Retry-After` skips retrying and falls over. |
| `CHAT_CONNECT_TIMEOUT_SECONDS` / `CHAT_READ_TIMEOUT_SECONDS` | `10` / `120` | Read = max silence between streamed chunks. |
| `CHAT_ALLOW_CUSTOM_MODELS` | `true` | `false` = only each provider's configured model is selectable. |
| `RATE_LIMIT_CHAT` | `30/minute` | Generation endpoints (verified user/org identity when authenticated; IP otherwise). |
| `RATE_LIMIT_CHAT_ADMIN_OPS` | `20/minute` | Provider health / connection-test endpoints. |

## File uploads & document intelligence (new in Milestone 2)

Details: `docs/FILE_INTELLIGENCE.md`.

| Setting | Default | Notes |
|---|---|---|
| `UPLOAD_DIR` | `data/uploads` | Server-side file storage (random names). Put on a persistent volume; back up with the DB. |
| `UPLOAD_MAX_BYTES` / `UPLOAD_MAX_IMAGE_BYTES` | 20 MB / 5 MB | Per file. Also cap body size in your reverse proxy. |
| `UPLOAD_USER_QUOTA_BYTES` | 500 MB | Per user. |
| `ATTACHMENTS_PER_CONVERSATION` / `ATTACHMENTS_PER_MESSAGE` | 10 / 5 | |
| `IMAGES_PER_TURN` | 3 | Newest images sent with each message. |
| `IMAGE_MAX_PIXELS` | 40,000,000 | Decompression-bomb guard for images. |
| `EXTRACT_TIMEOUT_SECONDS` | 45 | Hard wall-clock limit per file. |
| `EXTRACT_MEMORY_LIMIT_MB` | 2048 | Address-space limit for the parsing process (Linux/macOS only). |
| `EXTRACT_MAX_CHARS` | 2,000,000 | Extracted text stored per file. |
| `EXTRACT_PDF_MAX_PAGES` | 300 | |
| `EXTRACT_SHEET_MAX_SHEETS` / `_ROWS` / `_COLS` | 20 / 5000 / 50 | |
| `EXTRACT_OFFICE_MAX_UNCOMPRESSED_MB` | 200 | DOCX/XLSX/PPTX zip-bomb guard. |
| `ZIP_MAX_ENTRIES` / `ZIP_MAX_UNCOMPRESSED_MB` / `ZIP_MAX_RATIO` / `ZIP_MAX_FILE_READ_KB` | 5000 / 200 / 200 / 256 | |
| `ATTACHMENT_CONTEXT_CHARS` | 48000 | Max attachment text shown to the model per message. |
| `RATE_LIMIT_UPLOAD` | `20/minute` | |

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


## Milestone 4 coding projects and Docker

Coding project archives and extracted workspaces are stored beneath the server-managed data directory derived from `UPLOAD_DIR` (default: `data/uploads` sibling `data/coding_projects`). Do not place this directory in a web-served path or a shared user-controlled directory.

Optional settings:
- `CODING_MAX_PROJECT_BYTES=209715200`
- `CODING_EXECUTION_TIMEOUT_SECONDS=120`

Docker is mandatory for all project-code execution. If Docker CLI/daemon is unavailable, the API returns `NOT AVAILABLE` and refuses execution. No host fallback exists.

### Windows / Docker Desktop

1. Install Docker Desktop using the official Docker documentation.
2. Enable the WSL 2 backend on supported Windows installations and allocate adequate CPU/memory in Docker Desktop Settings > Resources.
3. Start Docker Desktop and wait for the engine to become ready.
4. In PowerShell, run `docker version` and `docker info`; both must return successfully.
5. Start LogGuardianAI with the backend's configured environment and open Coding projects.
6. If the interface reports `NOT AVAILABLE`, inspect Docker Desktop status and backend logs; do not enable host execution as a workaround.

The runner currently requests `--network=none`, a read-only root filesystem, non-root UID 65534, dropped Linux capabilities, `no-new-privileges`, PID/memory/CPU limits and a bounded tmpfs. Live Docker validation, disk quotas, custom seccomp policy and full output-flood resistance remain outstanding.

## Milestone 5 settings and memory

No new environment secrets are required. Apply Alembic migrations with the existing deployment process (`alembic upgrade head`). The memory feature is disabled by default per user. Users enable it in Settings and manually save notes. Retrieval is keyword-based and only includes unexpired entries matching the current message. Memory content is treated as untrusted reference context, current instructions take precedence, and external-provider redaction is applied through the existing chat governance redactor. The current summary implementation is extractive and does not require an additional model provider.

The supplied project does not contain a user-level tool permission engine; tool permissions are therefore not configurable through Milestone 5. Existing organization AI governance and provider restrictions remain authoritative.

## Milestone 6 file intelligence

Install the Python packages from `backend/requirements.txt`. For OCR, install the Tesseract executable separately. For legacy `.doc/.xls/.ppt` conversion, install LibreOffice and make `libreoffice` available on the backend PATH. See `docs/OCR_SETUP.md`.

- `IMAGE_EXTERNAL_AI_ENABLED=false` is the safe default. Setting it true is not sufficient by itself: organization external-AI policy and recorded consent must also allow transmission.
- `LOCAL_EMBEDDING_MODEL_PATH` optionally points to an already downloaded SentenceTransformer model directory. Empty means BM25 only. No model download is attempted.
- `LOCAL_EMBEDDING_SIMILARITY_THRESHOLD=0.45` is the local semantic cosine similarity threshold.

The optional `sentence-transformers` package and model are not installed by default. Local embedding model disk/RAM requirements depend on the selected model. There is no mandatory paid provider for BM25/OCR/table extraction.

## Milestone 7 multimodal configuration

See [`MULTIMODAL_AI.md`](MULTIMODAL_AI.md) for the complete provider/cost matrix. Optional settings are `MULTIMODAL_MAX_AUDIO_BYTES` (25 MiB), `MULTIMODAL_MAX_AUDIO_SECONDS` (60 seconds; `ffprobe` required for non-WAV), `MULTIMODAL_MAX_GENERATED_BYTES` (20 MiB), `MULTIMODAL_MAX_TEXT_CHARS` (200,000), `MULTIMODAL_OPENAI_BASE_URL=https://api.openai.com/v1`, `MULTIMODAL_OPENAI_STT_MODEL=whisper-1`, `MULTIMODAL_OPENAI_TTS_MODEL=gpt-4o-mini-tts`, and `MULTIMODAL_OPENAI_IMAGE_MODEL=gpt-image-1`.

Voice transcription, server MP3 TTS and image generation require an OpenAI server key or encrypted OpenAI user key, external AI enabled by deployment and organization policy, recorded organization consent, and `openai` in any organization provider allow-list. These calls can incur provider charges. Image pixel transmission additionally requires `IMAGE_EXTERNAL_AI_ENABLED=true`; it is false by default. Browser microphone capture requires HTTPS or localhost and a user-granted microphone permission. Generated artifacts are stored under `<UPLOAD_DIR>/generated`.


## Milestone 8 production settings

Production requires `JWT_SECRET` and `AI_KEY_ENCRYPTION_SECRET` of at least 32 characters, `JWT_ALGORITHM=HS256`, and `RATE_LIMIT_STORAGE_URL` using Redis (`redis://` or `rediss://`). `INITIAL_ADMIN_PASSWORD` is not a production bootstrap mechanism; use `ADMIN_BOOTSTRAP_PASSWORD` only for the explicit bootstrap command. `JWT_ISSUER` and `JWT_AUDIENCE` default to `logguardianai` and `logguardianai-api`.

## Milestone 9 worker

Production Compose starts a separate `worker` container using the same backend image and database configuration. For a manual deployment, run `python -m app.worker` from `backend/` with the production environment variables and PostgreSQL `DATABASE_URL`. Do not run multiple scheduler loops: production scheduler leader election is not implemented. The worker requires PostgreSQL for row-level queue claiming; SQLite is local single-worker development only.

The `backend/.env.example` file uses template placeholders for JWT, encryption and initial administrator credentials. Run `python scripts/generate_env.py` from the repository root to create random values in missing `.env` files. Production startup rejects template placeholders even when their string length would otherwise satisfy the minimum secret length.
