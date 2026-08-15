"""
Application configuration, loaded from environment variables (or a .env file).
Copy .env.example to .env and fill in your own values before running.
"""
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

    # --- Phase 6: Automatic Infrastructure Sync ---
    # In-process background loop (see app/services/infrastructure/sync.py)
    # that polls every enabled InfrastructureConnection, persists genuinely
    # new/changed InfrastructureEvents, updates connection health, and
    # triggers notifications/the InfrastructureAgent for meaningful events.
    # Disabled in the test suite (conftest sets this to false) so tests
    # control sync explicitly via POST /api/infrastructure/sync/run-now
    # instead of racing a background timer — same pattern as the Workflow
    # Automation Engine's scheduler.
    infrastructure_sync_enabled: bool = True
    infrastructure_sync_interval_seconds: int = 300


settings = Settings()
