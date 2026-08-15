"""
Real Docker inspection via the `docker` Python SDK (docker-py), talking to
the Docker Engine API over the socket/URL configured on the connection.
Read-only: only inspection/list/stats calls are ever made — no
start/stop/restart/remove. If the daemon can't be reached (no socket in this
environment, wrong URL, permission denied, etc.) every function returns a
structured `unavailable` result; nothing here fabricates containers.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from app.models import InfrastructureConnection
from app.services.infrastructure import connections as conn_service

RESTART_LOOP_THRESHOLD = 5          # restarts observed -> flagged as a restart loop
CPU_PRESSURE_PCT = 85.0             # % of a single core-equivalent budget
MEMORY_PRESSURE_PCT = 90.0          # % of the container's memory limit


def _client_for(conn: InfrastructureConnection):
    """Builds a docker.DockerClient for this connection's config. Raises
    ImportError if the `docker` package isn't installed, or any docker
    exception if the daemon can't be reached — both are caught by callers
    and translated into an `unavailable` status."""
    import docker  # local import: keeps this an optional runtime dependency

    base_url = (conn.config or {}).get("base_url")
    # NOTE: TLS-secured remote Docker hosts (client cert/key via
    # `conn_service.get_secret`) are not yet wired into docker.tls.TLSConfig
    # here — today this supports the unix socket / plain TCP cases used in
    # the test suite and local deployments. Documented as a follow-up rather
    # than half-implemented.
    if base_url:
        return docker.DockerClient(base_url=base_url, timeout=10)
    return docker.from_env(timeout=10)


def _uptime_seconds(started_at: str | None) -> float | None:
    if not started_at:
        return None
    try:
        started = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - started).total_seconds()
    except (ValueError, TypeError):
        return None


def _check_connection_sync(conn: InfrastructureConnection) -> dict:
    """Lightweight reachability check used by the "Test connection" API."""
    try:
        client = _client_for(conn)
        client.ping()
        info = client.version()
        return {
            "status": conn_service.STATUS_CONNECTED,
            "detail": f"Connected to Docker Engine {info.get('Version', 'unknown')}.",
        }
    except ImportError:
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": "The `docker` package is not installed."}
    except Exception as exc:  # noqa: BLE001 - any docker/network failure means "unavailable", not a crash
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": f"Could not reach Docker: {exc}"}


def _collect_sync(conn: InfrastructureConnection) -> dict:
    """Full inspection payload for the dashboard. Always returns a dict with
    a top-level `status`; only inspects `containers` etc. when status is
    'connected'."""
    try:
        client = _client_for(conn)
        client.ping()
    except ImportError:
        return {"status": "unavailable", "detail": "The `docker` package is not installed.", "containers": []}
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "detail": f"Could not reach Docker: {exc}", "containers": []}

    containers_out = []
    risks = []
    try:
        raw_containers = client.containers.list(all=True)
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "detail": f"Docker daemon reachable but listing containers failed: {exc}", "containers": []}

    for c in raw_containers:
        try:
            attrs = c.attrs
            state = attrs.get("State", {})
            restart_count = attrs.get("RestartCount", 0)
            health = (state.get("Health") or {}).get("Status")
            status = c.status  # running | exited | restarting | paused | dead | created

            cpu_pct = None
            mem_pct = None
            if status == "running":
                try:
                    stats = c.stats(stream=False)
                    cpu_pct = _calc_cpu_pct(stats)
                    mem_pct = _calc_mem_pct(stats)
                except Exception:  # noqa: BLE001 - stats are best-effort, never block the container listing
                    pass

            entry = {
                "id": c.short_id,
                "name": c.name,
                "image": attrs.get("Config", {}).get("Image"),
                "status": status,
                "health": health,
                "restart_count": restart_count,
                "uptime_seconds": _uptime_seconds(state.get("StartedAt")) if status == "running" else None,
                "ports": attrs.get("NetworkSettings", {}).get("Ports", {}),
                "networks": list((attrs.get("NetworkSettings", {}).get("Networks") or {}).keys()),
                "cpu_percent": cpu_pct,
                "memory_percent": mem_pct,
            }
            containers_out.append(entry)

            if restart_count >= RESTART_LOOP_THRESHOLD:
                risks.append({"type": "restart_loop", "severity": "critical", "resource": c.name,
                               "detail": f"{c.name} has restarted {restart_count} times."})
            if health == "unhealthy":
                risks.append({"type": "unhealthy_container", "severity": "warning", "resource": c.name,
                               "detail": f"{c.name} is reporting unhealthy."})
            if status in ("exited", "dead") and _looks_critical(c.name):
                risks.append({"type": "stopped_critical_container", "severity": "critical", "resource": c.name,
                               "detail": f"{c.name} is {status}."})
            if cpu_pct is not None and cpu_pct >= CPU_PRESSURE_PCT:
                risks.append({"type": "cpu_pressure", "severity": "warning", "resource": c.name,
                               "detail": f"{c.name} CPU usage at {cpu_pct:.1f}%."})
            if mem_pct is not None and mem_pct >= MEMORY_PRESSURE_PCT:
                risks.append({"type": "memory_pressure", "severity": "warning", "resource": c.name,
                               "detail": f"{c.name} memory usage at {mem_pct:.1f}%."})
        except Exception:  # noqa: BLE001 - one malformed container must not break the whole collection
            continue

    return {
        "status": "connected",
        "detail": None,
        "containers": containers_out,
        "risks": risks,
        "collected_at": datetime.utcnow().isoformat(),
    }


def _looks_critical(name: str) -> bool:
    """Heuristic only — used to decide whether a stopped container is worth
    flagging as a risk vs. an intentionally-stopped one-off/utility
    container. Never used to hide data, only to set severity."""
    lowered = name.lower()
    return any(term in lowered for term in ("db", "postgres", "mysql", "redis", "api", "backend", "gateway", "auth"))


def _calc_cpu_pct(stats: dict) -> float | None:
    try:
        cpu_delta = stats["cpu_stats"]["cpu_usage"]["total_usage"] - stats["precpu_stats"]["cpu_usage"]["total_usage"]
        system_delta = stats["cpu_stats"]["system_cpu_usage"] - stats["precpu_stats"]["system_cpu_usage"]
        online_cpus = stats["cpu_stats"].get("online_cpus") or len(
            stats["cpu_stats"]["cpu_usage"].get("percpu_usage") or [1]
        )
        if system_delta > 0 and cpu_delta >= 0:
            return (cpu_delta / system_delta) * online_cpus * 100.0
    except (KeyError, ZeroDivisionError, TypeError):
        pass
    return None


def _calc_mem_pct(stats: dict) -> float | None:
    try:
        usage = stats["memory_stats"]["usage"]
        limit = stats["memory_stats"]["limit"]
        if limit > 0:
            return (usage / limit) * 100.0
    except (KeyError, ZeroDivisionError, TypeError):
        pass
    return None


async def check_connection(conn: InfrastructureConnection) -> dict:
    """Async-safe wrapper: docker-py is fully synchronous, so the actual
    work runs in a worker thread via asyncio.to_thread rather than blocking
    the shared event loop for every other request/org. DockerClient(...,
    timeout=10) still bounds each individual call within that thread."""
    return await asyncio.to_thread(_check_connection_sync, conn)


async def collect(conn: InfrastructureConnection) -> dict:
    """Async-safe wrapper — see check_connection's docstring."""
    return await asyncio.to_thread(_collect_sync, conn)
