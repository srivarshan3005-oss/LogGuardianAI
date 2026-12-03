"""
Real, read-only Kubernetes inspection via the official `kubernetes` client
SDK. Only `list_*` / `read_*` calls are ever issued — no create/patch/delete,
so this can never perform a destructive cluster operation. A cluster that
can't be reached (no kubeconfig, wrong token, network unreachable, RBAC
denies list access, etc.) returns a structured `unavailable` result rather
than raising through to the dashboard or fabricating pods.
"""
from __future__ import annotations

import asyncio
import tempfile
from datetime import datetime, timezone

from app.models import InfrastructureConnection
from app.services.infrastructure import connections as conn_service

RESTART_THRESHOLD = 5  # container restarts observed on a pod -> flagged excessive
# The kubernetes SDK is fully synchronous (no asyncio support) and, unlike
# docker-py's DockerClient(timeout=...), its Configuration object has no
# built-in request timeout at all — an unreachable/black-holed API server
# (packets dropped, not actively refused) would otherwise hang the call for
# however long the OS-level TCP timeout is, which can be minutes. Every
# list_*/read_* call below passes _request_timeout explicitly.
_REQUEST_TIMEOUT = 15


def _api_clients_for(conn: InfrastructureConnection):
    """Returns (CoreV1Api, AppsV1Api). Supports two config styles:
      - config={"kubeconfig": true, "context": "..."}, secret=<kubeconfig YAML>
      - config={"api_server": "https://...", "verify_ssl": bool}, secret=<bearer token>
    Raises ImportError (SDK missing) or any kubernetes/urllib3 exception on
    an unreachable/misconfigured cluster; both are caught by callers."""
    from kubernetes import client, config as k8s_config

    cfg = conn.config or {}
    secret = conn_service.get_secret(conn)

    if cfg.get("kubeconfig"):
        if not secret:
            raise ValueError("kubeconfig connection type requires a stored kubeconfig secret.")
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write(secret)
            kubeconfig_path = f.name
        try:
            k8s_config.load_kube_config(config_file=kubeconfig_path, context=cfg.get("context"))
        finally:
            import os
            os.unlink(kubeconfig_path)
        api_client = client.ApiClient()
    else:
        api_server = cfg.get("api_server")
        if not api_server:
            raise ValueError("Kubernetes connection requires config.api_server (or config.kubeconfig=true).")
        configuration = client.Configuration()
        configuration.host = api_server
        configuration.verify_ssl = bool(cfg.get("verify_ssl", True))
        if secret:
            configuration.api_key["authorization"] = secret
            configuration.api_key_prefix["authorization"] = "Bearer"
        api_client = client.ApiClient(configuration)

    return client.CoreV1Api(api_client), client.AppsV1Api(api_client)


def _check_connection_sync(conn: InfrastructureConnection) -> dict:
    try:
        core, _apps = _api_clients_for(conn)
        version_info = core.api_client.call_api(
            "/version", "GET", response_type="object", _return_http_data_only=True,
            _request_timeout=_REQUEST_TIMEOUT,
        )
        v = version_info.get("gitVersion", "unknown") if isinstance(version_info, dict) else "unknown"
        # A cheap, genuinely read-only call that also validates RBAC access.
        core.list_namespace(limit=1, _request_timeout=_REQUEST_TIMEOUT)
        return {"status": conn_service.STATUS_CONNECTED, "detail": f"Connected to Kubernetes {v}."}
    except ImportError:
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": "The `kubernetes` package is not installed."}
    except ValueError as exc:
        return {"status": conn_service.STATUS_INVALID, "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": f"Could not reach Kubernetes: {exc}"}


def _collect_sync(conn: InfrastructureConnection) -> dict:
    try:
        core, apps = _api_clients_for(conn)
    except ImportError:
        return {"status": "unavailable", "detail": "The `kubernetes` package is not installed.", "namespaces": []}
    except ValueError as exc:
        return {"status": "invalid", "detail": str(exc), "namespaces": []}
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "detail": f"Could not reach Kubernetes: {exc}", "namespaces": []}

    target_namespace = (conn.config or {}).get("namespace")
    risks: list[dict] = []
    pods_out: list[dict] = []
    deployments_out: list[dict] = []

    try:
        pod_list = (
            core.list_namespaced_pod(target_namespace, _request_timeout=_REQUEST_TIMEOUT)
            if target_namespace else core.list_pod_for_all_namespaces(_request_timeout=_REQUEST_TIMEOUT)
        )
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "detail": f"Kubernetes reachable but listing pods failed: {exc}", "namespaces": []}

    for pod in pod_list.items:
        try:
            phase = pod.status.phase
            container_statuses = pod.status.container_statuses or []
            restart_count = sum(cs.restart_count for cs in container_statuses)
            waiting_reasons = [
                cs.state.waiting.reason for cs in container_statuses if cs.state and cs.state.waiting
            ]
            crash_loop = "CrashLoopBackOff" in waiting_reasons
            ready = all(cs.ready for cs in container_statuses) if container_statuses else False

            entry = {
                "name": pod.metadata.name,
                "namespace": pod.metadata.namespace,
                "phase": phase,
                "ready": ready,
                "restart_count": restart_count,
                "node": pod.spec.node_name,
                "start_time": pod.status.start_time.isoformat() if pod.status.start_time else None,
            }
            pods_out.append(entry)

            if crash_loop:
                risks.append({"type": "crash_loop_backoff", "severity": "critical",
                               "resource": pod.metadata.name, "namespace": pod.metadata.namespace,
                               "detail": f"{pod.metadata.name} is in CrashLoopBackOff."})
            elif phase == "Pending":
                risks.append({"type": "pending_pod", "severity": "warning",
                               "resource": pod.metadata.name, "namespace": pod.metadata.namespace,
                               "detail": f"{pod.metadata.name} has been Pending."})
            elif phase == "Failed":
                risks.append({"type": "failed_pod", "severity": "critical",
                               "resource": pod.metadata.name, "namespace": pod.metadata.namespace,
                               "detail": f"{pod.metadata.name} is in Failed phase."})
            if restart_count >= RESTART_THRESHOLD:
                risks.append({"type": "excessive_restarts", "severity": "warning",
                               "resource": pod.metadata.name, "namespace": pod.metadata.namespace,
                               "detail": f"{pod.metadata.name} has restarted {restart_count} times."})
        except Exception:  # noqa: BLE001 - one malformed pod must not break the whole collection
            continue

    try:
        deploy_list = (
            apps.list_namespaced_deployment(target_namespace, _request_timeout=_REQUEST_TIMEOUT)
            if target_namespace else apps.list_deployment_for_all_namespaces(_request_timeout=_REQUEST_TIMEOUT)
        )
        for d in deploy_list.items:
            desired = d.spec.replicas or 0
            available = d.status.available_replicas or 0
            entry = {
                "name": d.metadata.name,
                "namespace": d.metadata.namespace,
                "desired_replicas": desired,
                "available_replicas": available,
                "unavailable_replicas": d.status.unavailable_replicas or 0,
            }
            deployments_out.append(entry)
            if desired > 0 and available < desired:
                risks.append({"type": "unavailable_replicas", "severity": "warning",
                               "resource": d.metadata.name, "namespace": d.metadata.namespace,
                               "detail": f"{d.metadata.name}: {available}/{desired} replicas available."})
    except Exception:  # noqa: BLE001 - deployments are supplementary; pod data above still stands
        pass

    namespaces_seen = sorted({p["namespace"] for p in pods_out if p.get("namespace")})

    return {
        "status": "connected",
        "detail": None,
        "namespaces": namespaces_seen,
        "pods": pods_out,
        "deployments": deployments_out,
        "risks": risks,
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }


async def check_connection(conn: InfrastructureConnection) -> dict:
    """Async-safe wrapper: the kubernetes SDK is fully synchronous, so the
    actual work runs in a worker thread via asyncio.to_thread rather than
    blocking the shared event loop for every other request/org."""
    return await asyncio.to_thread(_check_connection_sync, conn)


async def collect(conn: InfrastructureConnection) -> dict:
    """Async-safe wrapper — see check_connection's docstring."""
    return await asyncio.to_thread(_collect_sync, conn)
