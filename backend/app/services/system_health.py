"""
Real system health metrics for the System Health page (GET /api/health/system).

Replaces the old random.uniform()-based mock and its hardcoded, unrelated
fake service list (payment-gateway, order-service, inventory-service — none
of which exist in this application). Everything here reports on the actual
running process and the actual components LogGuardian AI is built from:
the database, the configured AI providers, the workflow scheduler, and the
API itself.
"""
from __future__ import annotations

import logging
import time
from collections import deque
from threading import Lock

import psutil
from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger("logguardian.system_health")

from app.ai.providers.routing_policy import PROVIDERS
from app.config import settings

# --- Process start time, for real uptime (not a fabricated "30-day uptime %"
# that would require historical monitoring data this app doesn't collect) ---
_PROCESS_START = time.monotonic()


def get_process_uptime_seconds() -> int:
    return int(time.monotonic() - _PROCESS_START)


# --- Request latency: a small in-memory rolling window populated by the
# timing middleware in app/main.py. Bounded deque, thread-safe (a request
# thread pool / async workers can append concurrently), no persistence
# needed — this is a live "how's the API doing right now" signal, not an
# audit trail. ---
_LATENCY_WINDOW = 200
_recent_latencies_ms: deque[float] = deque(maxlen=_LATENCY_WINDOW)
_latency_lock = Lock()


def record_request_latency_ms(duration_ms: float) -> None:
    with _latency_lock:
        _recent_latencies_ms.append(duration_ms)


def get_average_api_latency_ms() -> float | None:
    with _latency_lock:
        if not _recent_latencies_ms:
            return None
        return round(sum(_recent_latencies_ms) / len(_recent_latencies_ms), 1)


# --- Host resource usage (real, via psutil) ---

def get_resource_usage() -> dict:
    # interval=None uses the non-blocking mode (compares against the last
    # call); the process that imports this module makes an initial call at
    # import time below so the very first request doesn't report a bogus 0.0.
    cpu = psutil.cpu_percent(interval=None)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    return {
        "cpu_pct": round(cpu, 1),
        "memory_pct": round(mem.percent, 1),
        "memory_used_mb": round(mem.used / (1024 * 1024), 1),
        "memory_total_mb": round(mem.total / (1024 * 1024), 1),
        "disk_pct": round(disk.percent, 1),
        "disk_used_gb": round(disk.used / (1024 ** 3), 1),
        "disk_total_gb": round(disk.total / (1024 ** 3), 1),
    }


# Prime psutil's internal sample so the first real request gets a meaningful
# CPU reading instead of the "first call always returns 0.0" placeholder.
psutil.cpu_percent(interval=None)


# --- Database health (real: executes SELECT 1 against the actual configured
# database via the existing SQLAlchemy session, never a second DB system) ---

def check_database(db: Session) -> dict:
    start = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start) * 1000, 1)
        status = "healthy" if latency_ms < 200 else "degraded"
        return {"name": "database", "status": status, "latency_ms": latency_ms, "detail": None}
    except Exception as exc:  # noqa: BLE001 — must never raise into the health endpoint
        # Never include the connection string / credentials — just the
        # exception's class name, which is enough to diagnose without
        # leaking secrets.
        logger.error("database health check failed: %s", type(exc).__name__)
        return {
            "name": "database",
            "status": "unhealthy",
            "latency_ms": None,
            "detail": type(exc).__name__,
        }


# --- AI provider health (real: reuses the same AIProvider.is_configured()
# used by GET /api/ai/providers/status — no second implementation) ---

def check_ai_providers() -> list[dict]:
    results = []
    for name, provider in PROVIDERS.items():
        configured = provider.is_configured()
        # The heuristic provider needs no configuration and is always
        # available as the guaranteed fallback — "healthy" rather than
        # "not_configured" reflects that it's genuinely ready to serve.
        if name == "heuristic":
            status = "healthy"
            detail = "Always available (no API key required)"
        elif configured:
            status = "healthy"
            detail = "API key configured"
        else:
            status = "not_configured"
            detail = "No API key configured"
        results.append({"name": f"ai-provider-{name}", "status": status, "latency_ms": None, "detail": detail})
    return results


# --- Other real application components ---

def check_workflow_scheduler() -> dict:
    if settings.workflow_scheduler_enabled:
        return {
            "name": "workflow-scheduler",
            "status": "healthy",
            "latency_ms": None,
            "detail": f"Running (interval: {settings.workflow_scheduler_interval_seconds}s)",
        }
    return {
        "name": "workflow-scheduler",
        "status": "disabled",
        "latency_ms": None,
        "detail": "Disabled via WORKFLOW_SCHEDULER_ENABLED",
    }


def check_rate_limiter() -> dict:
    return {
        "name": "rate-limiter",
        "status": "healthy" if settings.rate_limit_enabled else "disabled",
        "latency_ms": None,
        "detail": "Enabled" if settings.rate_limit_enabled else "Disabled via RATE_LIMIT_ENABLED",
    }


def get_services(db: Session) -> list[dict]:
    """Every real component this application is actually built from —
    replaces the old hardcoded, unrelated fake service list."""
    services = [check_database(db)]
    services.extend(check_ai_providers())
    services.append(check_workflow_scheduler())
    services.append(check_rate_limiter())
    return services


def get_system_health(db: Session) -> dict:
    resources = get_resource_usage()
    services = get_services(db)
    db_service = next(s for s in services if s["name"] == "database")

    return {
        "cpu_pct": resources["cpu_pct"],
        "memory_pct": resources["memory_pct"],
        "memory_used_mb": resources["memory_used_mb"],
        "memory_total_mb": resources["memory_total_mb"],
        "disk_pct": resources["disk_pct"],
        "disk_used_gb": resources["disk_used_gb"],
        "disk_total_gb": resources["disk_total_gb"],
        "uptime_seconds": get_process_uptime_seconds(),
        "api_latency_ms": get_average_api_latency_ms(),
        "db_latency_ms": db_service["latency_ms"],
        "db_status": db_service["status"],
        "services": services,
    }
