"""
Application configuration, loaded from environment variables (or a .env file).
Copy .env.example to .env and fill in your own values before running.
"""
import re

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Core ---
    app_name: str = "LogGuardian AI API"
    environment: str = "development"
    # PostgreSQL is now the only supported database (Phase 1). The old SQLite
    # file (see database_url_sqlite_backup) is kept only as a migration source
    # / backup — the running application no longer reads or writes it.
    database_url: str = "postgresql+psycopg2://postgres:logguardian_dev@localhost:5432/logguardian"
    database_url_sqlite_backup: str = "sqlite:///./logguardian.db"

    # --- Auth ---
    # Generate a real secret with: python -c "import secrets; print(secrets.token_hex(32))"
    jwt_secret: str = "CHANGE_ME_INSECURE_DEV_SECRET"
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "logguardianai"
    jwt_audience: str = "logguardianai-api"
    jwt_expire_minutes: int = 60 * 12  # 12 hours

    # --- User AI API key encryption ("Bring Your Own AI API Key") ---
    # Symmetric-encryption secret for user-supplied personal AI provider API
    # keys at rest (see app/services/encryption.py). Deliberately separate
    # from jwt_secret — rotating one must never invalidate the other.
    ai_key_encryption_secret: str = "CHANGE_ME_INSECURE_ENCRYPTION_SECRET"

    # --- Rate limiting (Phase 1) ---
    rate_limit_enabled: bool = True
    rate_limit_login: str = "10/minute"
    rate_limit_register: str = "5/minute"
    rate_limit_forgot_password: str = "5/minute"

    # --- Initial admin bootstrap ---
    # Used ONCE, on first boot with an empty users table, to create a single
    # real (hashed-password) admin row in the database. After that, every
    # account — including this one — is a normal row in the `users` table.
    initial_admin_username: str = "admin"
    initial_admin_password: str = "changeme123"
    seed_demo_data_on_startup: bool = False
    rate_limit_storage_url: str = ""
    # Default organization every bootstrapped/migrated user belongs to until
    # real multi-tenant org management (Phase 4) lets them create/join others.
    default_organization_slug: str = "default"
    default_organization_name: str = "Default Organization"

    # --- AI Provider Abstraction Layer (Phase 1) ---
    # Which provider to try first. Adapters are only used if their API key is
    # configured; the heuristic engine is always available as the final,
    # zero-config fallback so the app keeps working with no keys at all.
    ai_provider_default: str = "claude"
    ai_provider_fallback_order: list[str] = ["claude", "openai", "gemini", "heuristic"]

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5"
    anthropic_api_base: str = "https://api.anthropic.com/v1/messages"
    anthropic_version: str = "2023-06-01"

    openai_api_key: str = ""
    openai_model: str = "gpt-5"
    openai_api_base: str = "https://api.openai.com/v1/chat/completions"

    google_api_key: str = ""
    google_model: str = "gemini-2.5-pro"
    google_api_base: str = "https://generativelanguage.googleapis.com/v1beta/models"

    # --- Milestone 1: Universal chat (streaming, multi-turn) ---
    # Local models via Ollama (https://ollama.com — free and open source, runs
    # on your own hardware). Disabled by default so the "auto" provider chain
    # does not waste a connection attempt on every message when Ollama isn't
    # installed; set OLLAMA_ENABLED=true to use it. Ollama is classified as a
    # LOCAL provider: it keeps working when an organization disables external AI.
    ollama_enabled: bool = False
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"

    # Any server that speaks the OpenAI chat-completions protocol (Groq,
    # OpenRouter, Together, LM Studio, vLLM, llama.cpp server, ...). The base
    # URL is operator-supplied server configuration (NOT end-user input, which
    # is what keeps this from being an SSRF vector) and should include the
    # version prefix, e.g. https://api.groq.com/openai/v1 or http://localhost:1234/v1.
    # Set OPENAI_COMPATIBLE_IS_LOCAL=true only if the endpoint runs on
    # infrastructure you control; it is then treated as a local provider for
    # governance purposes (usable even when external AI is disabled).
    openai_compatible_base_url: str = ""
    openai_compatible_api_key: str = ""
    openai_compatible_model: str = ""
    openai_compatible_label: str = "OpenAI-compatible"
    openai_compatible_is_local: bool = False

    # "auto" provider selection tries these in order (only configured and
    # governance-permitted ones). Local first so a free local model wins when present.
    ai_chat_provider_order: list[str] = ["ollama", "claude", "openai", "gemini", "openai_compatible"]
    chat_connect_timeout_seconds: float = 10.0
    chat_read_timeout_seconds: float = 120.0   # max silence between streamed chunks
    chat_max_retries: int = 2                  # retries per provider, before the first token only
    chat_retry_after_cap_seconds: float = 8.0  # never sleep longer than this for a Retry-After
    chat_max_output_tokens: int = 4096
    chat_max_context_tokens: int = 24000       # estimated (chars/4) history budget sent to the model
    chat_max_message_chars: int = 32000
    # If False, users may only select the configured default model of each provider.
    chat_allow_custom_models: bool = True
    rate_limit_chat: str = "30/minute"
    rate_limit_chat_admin_ops: str = "20/minute"   # provider health/test endpoints

    # --- Milestone 2: file & document intelligence ---
    upload_dir: str = "data/uploads"             # server-side storage (never user-controlled paths)
    multimodal_max_audio_bytes: int = 25 * 1024 * 1024
    multimodal_max_audio_seconds: int = 60
    multimodal_max_generated_bytes: int = 20 * 1024 * 1024
    multimodal_max_text_chars: int = 200000
    multimodal_openai_base_url: str = "https://api.openai.com/v1"
    multimodal_openai_stt_model: str = "whisper-1"
    multimodal_openai_tts_model: str = "gpt-4o-mini-tts"
    multimodal_openai_image_model: str = "gpt-image-1"

    # --- Local, offline voice (free / open source; see scripts/install_local_voice.py) ---
    # STT: Whisper (ONNX export) run through sherpa-onnx.  TTS: Piper.  Both optional: when the model files
    # or binaries are absent the engine reports "unavailable" and nothing is faked.
    local_voice_enabled: bool = True
    local_stt_model_dir: str = "data/voice/sherpa-onnx-whisper-tiny.en"
    local_stt_language: str = "en"
    local_stt_threads: int = 2
    local_tts_piper_binary: str = "data/voice/piper/piper"
    local_tts_voices_dir: str = "data/voice/voices"
    local_tts_default_voice: str = "en-us-lessac-low"
    local_tts_max_chars: int = 4000
    local_voice_timeout_seconds: int = 60

    # --- Website Builder real build (Vite + React); see scripts/install_site_toolchain.py ---
    site_toolchain_dir: str = "data/site_toolchain"
    upload_max_bytes: int = 20 * 1024 * 1024     # per file
    upload_max_image_bytes: int = 5 * 1024 * 1024
    upload_user_quota_bytes: int = 500 * 1024 * 1024
    attachments_per_conversation: int = 10
    attachments_per_message: int = 5
    image_max_pixels: int = 40_000_000
    images_per_turn: int = 3                     # newest images of the conversation sent with each turn
    image_external_ai_enabled: bool = False      # explicit server opt-in; org external-AI consent is also required
    local_embedding_model_path: str = ""        # optional pre-downloaded SentenceTransformer model directory; never downloads automatically
    local_embedding_similarity_threshold: float = 0.45

    # --- Milestone 3: optional web search providers ---
    searxng_base_url: str = ""
    brave_search_api_key: str = ""
    tavily_api_key: str = ""
    research_max_results: int = 10
    # Parsing happens in a separate, resource-limited, secret-free process.
    extract_timeout_seconds: int = 45
    extract_memory_limit_mb: int = 2048
    extract_worker_file_limit_mb: int = 256  # per-file temp/output cap for OCR and Office conversion
    extract_max_chars: int = 2_000_000           # stored extracted text per attachment
    extract_pdf_max_pages: int = 300
    # --- OCR (Tesseract). Runs only inside the isolated extraction worker. ---
    tesseract_cmd: str = ""              # full path to tesseract(.exe); empty = PATH, then the standard Windows install folders
    tessdata_prefix: str = ""            # optional folder holding *.traineddata (normally not needed)
    ocr_languages: str = "eng"           # e.g. "eng+deu"; each language pack must be installed
    ocr_max_pages: int = 50              # scanned PDF pages / image frames OCR'd per file (the rest are reported, not silently dropped)
    ocr_max_pixels: int = 25_000_000     # larger pages/images are downscaled before OCR (bounds memory and CPU time)
    ocr_page_timeout_seconds: int = 20   # one OCR call; a stuck Tesseract is killed
    ocr_time_budget_seconds: int = 0     # all OCR for one file; 0 = 60% of EXTRACT_TIMEOUT_SECONDS. Pages left over are reported.
    extract_max_concurrent: int = 0      # simultaneous extraction workers; 0 = max(2, CPU cores / 2)
    extract_queue_seconds: int = 20      # how long an upload waits for a free worker before a 503
    extract_sheet_max_sheets: int = 20
    extract_sheet_max_rows: int = 5000
    extract_sheet_max_cols: int = 50
    extract_office_max_uncompressed_mb: int = 200  # docx/xlsx/pptx zip-bomb guard
    zip_max_entries: int = 5000
    zip_max_uncompressed_mb: int = 200
    zip_max_ratio: int = 200                     # uncompressed/compressed, per entry
    zip_max_file_read_kb: int = 256              # per file included in the project text
    attachment_context_chars: int = 48000        # budget of attachment text injected per turn
    rate_limit_upload: str = "20/minute"

    # --- Milestone 4: coding project storage ---
    coding_max_project_bytes: int = 200 * 1024 * 1024
    coding_execution_timeout_seconds: int = 120

    # --- AI Data Governance Layer (Phase 1) ---
    # Hard, org-independent default: if False, no request is ever sent to an
    # external provider regardless of org settings — only the local heuristic
    # engine runs. Per-org settings (stored in the DB) can further restrict
    # this default but never loosen it.
    allow_external_ai_default: bool = True
    ai_redaction_enabled: bool = True

    # --- CORS ---
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    # --- Phase 2: Code Intelligence (read-only GitHub integration) ---
    # Optional. Public repos work with no token at all (60 req/hr GitHub
    # rate limit); set a read-only personal access token to raise that to
    # 5000 req/hr or to index a private repo the token can read.
    github_token: str = ""

    # --- Workflow Automation Engine ---
    # The in-process scheduler loop (see app/services/workflow_engine.py)
    # that checks scheduled/incident_risk/health_score triggers. Disabled
    # in the test suite (conftest sets this to false) so tests control
    # trigger evaluation explicitly via POST /api/workflows/scheduler/run-due
    # instead of racing a background timer.
    workflow_scheduler_enabled: bool = True
    workflow_scheduler_interval_seconds: int = 60

    # --- Phase 6: Automatic Infrastructure Sync ---
    # In-process background loop (see app/services/infrastructure/sync.py)
    # that polls enabled InfrastructureConnections, persists deduplicated
    # InfrastructureEvents, updates connection health, and notifies/triggers
    # the InfrastructureAgent for meaningful changes. Disabled in the test
    # suite (conftest sets this to false) so tests drive sync explicitly via
    # POST /api/infrastructure/sync/run-now instead of racing a timer.
    infrastructure_sync_enabled: bool = True
    infrastructure_sync_interval_seconds: int = 300



    @field_validator("ocr_languages")
    @classmethod
    def _valid_ocr_languages(cls, value: str) -> str:
        # Becomes Tesseract's -l argument (never a shell string); accept only "eng" / "eng+deu" shaped values.
        if not re.fullmatch(r"[A-Za-z0-9_]{2,24}(\+[A-Za-z0-9_]{2,24}){0,4}", value or ""):
            raise ValueError("OCR_LANGUAGES must look like 'eng' or 'eng+deu'")
        return value

settings = Settings()
