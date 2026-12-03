"""
Phase 7 — Infrastructure Intelligence re-audit regression tests.

Finding: docker_collector and kubernetes_collector wrap fully-synchronous
SDK calls (docker-py, kubernetes-client — neither has asyncio support) in
`async def` functions with no asyncio.to_thread/executor offloading. Since
the whole FastAPI app shares one asyncio event loop, a slow or hung
Docker/Kubernetes connection during a background sync would block *every*
other request across *every* organization for the duration of the call —
and the kubernetes client had no request timeout configured at all, so a
black-holed (packets silently dropped, not actively refused) API server
could hang far longer than docker-py's bounded 10s client timeout.

Fixed by moving the synchronous SDK work into asyncio.to_thread and adding
an explicit _request_timeout to every kubernetes API call.

These tests prove the event loop stays responsive (a concurrent task keeps
making progress) while a slow collector call is in flight, using a real
blocking call (time.sleep) monkeypatched into the collectors' sync-layer
entry points — not a live Docker/Kubernetes cluster, which isn't available
in this sandbox. This is a mocked-blocking-call test, not a live-integration
test; it proves the offloading mechanism works, not that a real Docker/K8s
daemon is reachable.
"""
import asyncio
import time

import pytest

from app.services.infrastructure import docker_collector, kubernetes_collector


def _conn(connection_type: str, config: dict | None = None) -> "InfrastructureConnection":
    from app.models import InfrastructureConnection
    return InfrastructureConnection(
        id="INF-threadtest", organization_id="ORG-test", name="test",
        connection_type=connection_type, config=config or {}, enabled=True,
    )


async def test_docker_collect_does_not_block_event_loop(monkeypatch):
    """While docker_collector.collect() is 'stuck' in a slow synchronous
    call, a concurrent asyncio task must still make progress — proving the
    work runs off the event loop thread."""
    def _slow_sync_collect(conn):
        time.sleep(0.3)
        return {"status": "connected", "detail": None, "containers": [], "risks": []}

    monkeypatch.setattr(docker_collector, "_collect_sync", _slow_sync_collect)

    ticks = {"n": 0}

    async def _ticker():
        while True:
            ticks["n"] += 1
            await asyncio.sleep(0.02)

    ticker_task = asyncio.create_task(_ticker())
    await docker_collector.collect(_conn("docker"))
    ticker_task.cancel()
    try:
        await ticker_task
    except asyncio.CancelledError:
        pass

    # ~0.3s of blocking work at a 0.02s tick period should yield well over
    # a handful of ticks if the event loop was free to keep running.
    assert ticks["n"] >= 5


async def test_kubernetes_collect_does_not_block_event_loop(monkeypatch):
    def _slow_sync_collect(conn):
        time.sleep(0.3)
        return {"status": "connected", "detail": None, "namespaces": [], "pods": [], "deployments": [], "risks": []}

    monkeypatch.setattr(kubernetes_collector, "_collect_sync", _slow_sync_collect)

    ticks = {"n": 0}

    async def _ticker():
        while True:
            ticks["n"] += 1
            await asyncio.sleep(0.02)

    ticker_task = asyncio.create_task(_ticker())
    await kubernetes_collector.collect(_conn("kubernetes", config={"api_server": "https://example.invalid"}))
    ticker_task.cancel()
    try:
        await ticker_task
    except asyncio.CancelledError:
        pass

    assert ticks["n"] >= 5


async def test_docker_check_connection_offloaded_to_thread(monkeypatch):
    """Same guarantee for check_connection (the 'Test connection' API path)."""
    calls = {"thread_ident": None, "main_ident": None}
    import threading

    def _slow_sync_check(conn):
        calls["thread_ident"] = threading.get_ident()
        time.sleep(0.05)
        return {"status": "connected", "detail": "ok"}

    monkeypatch.setattr(docker_collector, "_check_connection_sync", _slow_sync_check)
    calls["main_ident"] = threading.get_ident()

    result = await docker_collector.check_connection(_conn("docker"))
    assert result["status"] == "connected"
    assert calls["thread_ident"] is not None
    assert calls["thread_ident"] != calls["main_ident"]  # ran on a worker thread, not the event loop thread


async def test_kubernetes_collect_calls_pass_request_timeout(monkeypatch):
    """Regression guard for the missing-timeout finding: every blocking
    kubernetes SDK call in the collect() path must pass _request_timeout,
    or a black-holed API server could hang indefinitely."""
    seen_kwargs = {}

    class _FakeCore:
        def list_pod_for_all_namespaces(self, **kwargs):
            seen_kwargs["pods"] = kwargs
            class _L:
                items = []
            return _L()

    class _FakeApps:
        def list_deployment_for_all_namespaces(self, **kwargs):
            seen_kwargs["deployments"] = kwargs
            class _L:
                items = []
            return _L()

    monkeypatch.setattr(kubernetes_collector, "_api_clients_for", lambda conn: (_FakeCore(), _FakeApps()))

    await kubernetes_collector.collect(_conn("kubernetes", config={"api_server": "https://example.invalid"}))

    assert seen_kwargs["pods"].get("_request_timeout") == kubernetes_collector._REQUEST_TIMEOUT
    assert seen_kwargs["deployments"].get("_request_timeout") == kubernetes_collector._REQUEST_TIMEOUT


async def test_kubernetes_check_connection_passes_request_timeout(monkeypatch):
    seen_kwargs = {}

    class _FakeCore:
        def list_namespace(self, **kwargs):
            seen_kwargs["list_namespace"] = kwargs
            class _L:
                items = []
            return _L()

        class api_client:
            @staticmethod
            def call_api(*args, **kwargs):
                seen_kwargs["call_api"] = kwargs
                return {"gitVersion": "v1.30.0"}

    monkeypatch.setattr(kubernetes_collector, "_api_clients_for", lambda conn: (_FakeCore(), None))

    result = await kubernetes_collector.check_connection(_conn("kubernetes", config={"api_server": "https://example.invalid"}))
    assert result["status"] == "connected"
    assert seen_kwargs["list_namespace"].get("_request_timeout") == kubernetes_collector._REQUEST_TIMEOUT
    assert seen_kwargs["call_api"].get("_request_timeout") == kubernetes_collector._REQUEST_TIMEOUT
