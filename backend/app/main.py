import asyncio
import time
import uuid
from contextlib import asynccontextmanager
import logging
import re

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded

from app.config import settings
from app.database import Base, engine, SessionLocal
from app.rate_limit import limiter
from app.request_context import RequestIdFilter, request_id_var
from app.services import system_health
from app.services.seed_data import seed_logs, seed_knowledge_base, seed_admin_user, seed_default_organization
from app.routers import (
    plugins, auth, logs, incidents, analysis, chat, knowledge_base, reports, comms, dashboard, health,
    ai_governance, audit, repositories, repository_diff, repository_assistant, incident_prediction,
    multi_agent, workflows, workspaces, user_ai_settings, infrastructure, tasks,
    conversations, chat_providers, attachments, tools_research, coding, conversation_intelligence, multimodal,
    plugin_runtime, agent_tools, data_analysis, website_builder,
)
from app.services.workflow_engine import scheduler_loop
from app.services.infrastructure.sync import sync_loop as infrastructure_sync_loop
from app.services.agent_tool_gateway import agent_approval_expiry_loop

logger = logging.getLogger("logguardian")

# Structured-enough without a hard dependency on a JSON logging library:
# every log line from every "logguardian.*" logger carries a request_id (or
# "-" outside a request), so log lines from a single request — across
# routers, services, and any background_tasks it kicked off synchronously —
# can be correlated by grepping one ID.
_log_handler = logging.StreamHandler()
_log_handler.addFilter(RequestIdFilter())
_log_handler.setFormatter(logging.Formatter(
    "%(asctime)s %(levelname)s [request_id=%(request_id)s] %(name)s: %(message)s"
))
logging.getLogger("logguardian").addHandler(_log_handler)
logging.getLogger("logguardian").setLevel(logging.INFO)
# Deliberately leaves propagate=True (the default): pytest's caplog capture
# mechanism attaches its own handler at the root logger, and a bare
# `propagate=False` here would silently break `caplog.at_level(...,
# logger="logguardian")` in tests that assert on warning/error log content
# (see tests/test_phase7_hardening.py) without producing double-printed
# lines in practice, since nothing else configures a root handler.

INSECURE_DEFAULT_JWT_SECRET = "CHANGE_ME_INSECURE_DEV_SECRET"
INSECURE_DEFAULT_AI_KEY_ENCRYPTION_SECRET = "CHANGE_ME_INSECURE_ENCRYPTION_SECRET"



def validate_production_configuration(config=settings) -> None:
    """Fail closed before serving traffic when production secrets/infra are unsafe."""
    if config.environment.lower() != "production":
        return
    def is_placeholder(value: str) -> bool:
        normalized = (value or "").strip().lower()
        return (not normalized or normalized.startswith(("replace_with", "change_me", "your_", "your-"))
                or normalized in {"changeme", "secret", "password"})

    if is_placeholder(config.jwt_secret) or config.jwt_secret == INSECURE_DEFAULT_JWT_SECRET or len(config.jwt_secret) < 32:
        raise RuntimeError("Production requires a unique, generated JWT_SECRET of at least 32 characters; template placeholders are not accepted.")
    if is_placeholder(config.ai_key_encryption_secret) or config.ai_key_encryption_secret == INSECURE_DEFAULT_AI_KEY_ENCRYPTION_SECRET or len(config.ai_key_encryption_secret) < 32:
        raise RuntimeError("Production requires a unique, generated AI_KEY_ENCRYPTION_SECRET of at least 32 characters; template placeholders are not accepted.")
    if config.jwt_algorithm != "HS256":
        raise RuntimeError("Production JWT algorithm must be HS256.")
    if not config.rate_limit_storage_url.startswith(("redis://", "rediss://")):
        raise RuntimeError("Production requires RATE_LIMIT_STORAGE_URL pointing to shared Redis; in-memory limits are not distributed.")
    if getattr(config, "workflow_scheduler_enabled", False) or getattr(config, "infrastructure_sync_enabled", False):
        raise RuntimeError("In-process schedulers must be disabled in production until a single distributed worker is deployed.")
    if config.initial_admin_password and (
        config.initial_admin_password.lower() in {"changeme123", "admin", "password", "password123"}
        or is_placeholder(config.initial_admin_password)
    ):
        raise RuntimeError("INITIAL_ADMIN_PASSWORD contains a known default or template placeholder; use the admin bootstrap command.")

@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_production_configuration()
    if settings.jwt_secret == INSECURE_DEFAULT_JWT_SECRET:
        message = (
            "JWT_SECRET is still the insecure default. Set a real secret in .env "
            "before deploying (python -c \"import secrets; print(secrets.token_hex(32))\")."
        )
        if settings.environment == "production":
            raise RuntimeError(message)
        logger.warning(message)

    if settings.ai_key_encryption_secret == INSECURE_DEFAULT_AI_KEY_ENCRYPTION_SECRET:
        message = (
            "AI_KEY_ENCRYPTION_SECRET is still the insecure default. Set a real secret in .env "
            "before deploying (python -c \"import secrets; print(secrets.token_hex(32))\") — "
            "this key protects every user's personal AI API key at rest."
        )
        if settings.environment == "production":
            raise RuntimeError(message)
        logger.warning(message)

    # Schema lifecycle is managed by Alembic, never create_all in production.
    # Demo records and implicit admin bootstrap are development-only.
    if settings.environment.lower() in {"development", "dev", "test", "testing"}:
        Base.metadata.create_all(bind=engine)
        if settings.seed_demo_data_on_startup:
            db = SessionLocal()
            try:
                default_org = seed_default_organization(db)
                seed_admin_user(db, organization_id=default_org.id)
                seed_logs(db, organization_id=default_org.id)
                seed_knowledge_base(db, organization_id=default_org.id)
            finally:
                db.close()

    approval_expiry_task = asyncio.create_task(agent_approval_expiry_loop())

    scheduler_task = None
    if settings.workflow_scheduler_enabled:
        scheduler_task = asyncio.create_task(scheduler_loop(settings.workflow_scheduler_interval_seconds))

    infrastructure_sync_task = None
    if settings.infrastructure_sync_enabled:
        infrastructure_sync_task = asyncio.create_task(
            infrastructure_sync_loop(settings.infrastructure_sync_interval_seconds)
        )

    yield

    for task in (approval_expiry_task, scheduler_task, infrastructure_sync_task):
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass




class AgentToolBodyLimitMiddleware:
    """Bound request bytes before FastAPI/Pydantic parses agent tool payloads."""
    MAX_BYTES = 16 * 1024

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") != "POST" or not scope.get("path", "").startswith("/api/v1/agent-tools/invoke/"):
            await self.app(scope, receive, send)
            return
        chunks = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.MAX_BYTES:
                body = b'{"detail":"Agent tool request body exceeds the 16 KB transport limit."}'
                await send({"type":"http.response.start","status":413,
                            "headers":[(b"content-type",b"application/json"),(b"content-length",str(len(body)).encode())]})
                await send({"type":"http.response.body","body":body})
                return
            chunks.append(message)
            if not message.get("more_body", False):
                break
        async def replay():
            if chunks:
                return chunks.pop(0)
            return await receive()
        await self.app(scope, replay, send)


app = FastAPI(
    title=settings.app_name,
    description="Real backend for LogGuardian AI — log ingestion, AI-powered incident analysis "
                 "(via a provider-independent AI abstraction + governance layer), knowledge base, "
                 "reports, and communication center.",
    version="1.1.0",
    lifespan=lifespan,
)

app.add_middleware(AgentToolBodyLimitMiddleware)

# --- Rate limiting (Phase 1) ---
app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests. Please wait a moment and try again."},
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def track_request_latency(request: Request, call_next):
    """Assigns a per-request correlation ID (honoring an inbound X-Request-ID
    if the caller/load balancer already set one), echoes it back on the
    response so client-side error reports can be matched to server logs,
    and feeds the rolling API-latency window used by GET /api/health/system.
    Excludes the health endpoints themselves so polling System Health doesn't
    skew its own "recent API latency" metric downward."""
    inbound_request_id = request.headers.get("X-Request-ID", "")
    request_id = inbound_request_id if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", inbound_request_id) else uuid.uuid4().hex
    token = request_id_var.set(request_id)
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # An exception that escaped every route handler and every other
        # middleware — always worth a server-side log with the request_id
        # attached, even though FastAPI/Starlette's own error handling
        # still turns this into a generic 500 response (no internal detail
        # or stack trace is ever sent to the client).
        logger.exception("unhandled exception processing %s %s", request.method, request.url.path)
        raise
    finally:
        request_id_var.reset(token)
    if not request.url.path.startswith("/api/health"):
        duration_ms = (time.perf_counter() - start) * 1000
        system_health.record_request_latency_ms(duration_ms)
    response.headers["X-Request-ID"] = request_id
    return response


from app import models_plugin as _models_plugin  # noqa: F401  (registers plugin tables; must NOT rebind the FastAPI name `app`)
app.include_router(plugins.router)
app.include_router(plugin_runtime.router)
app.include_router(agent_tools.router)
app.include_router(data_analysis.router)
app.include_router(website_builder.router)
app.include_router(auth.router)
app.include_router(logs.router)
app.include_router(incidents.router)
app.include_router(analysis.router)
app.include_router(chat.router)
app.include_router(knowledge_base.router)
app.include_router(reports.router)
app.include_router(comms.router)
app.include_router(dashboard.router)
app.include_router(health.router)
app.include_router(ai_governance.router)
app.include_router(ai_governance.providers_router)
app.include_router(audit.router)
app.include_router(repositories.router)
app.include_router(repository_diff.router)
app.include_router(repository_assistant.router)
app.include_router(incident_prediction.router)
app.include_router(multi_agent.router)
app.include_router(workflows.router)
app.include_router(tasks.router)
app.include_router(workspaces.router)
app.include_router(user_ai_settings.router)
app.include_router(conversation_intelligence.router)
app.include_router(infrastructure.router)
app.include_router(conversations.router)
app.include_router(conversations.folders_router)
app.include_router(chat_providers.router)
app.include_router(attachments.router)
app.include_router(multimodal.router)
app.include_router(tools_research.router)
app.include_router(coding.router)


@app.get("/")
def root():
    return {
        "name": settings.app_name,
        "status": "running",
        "docs": "/docs",
        "ai_providers_configured": {
            "claude": bool(settings.anthropic_api_key),
            "openai": bool(settings.openai_api_key),
            "gemini": bool(settings.google_api_key),
            "heuristic": True,
            "ollama": bool(settings.ollama_enabled),
            "openai_compatible": bool(settings.openai_compatible_base_url and settings.openai_compatible_model),
        },
    }
