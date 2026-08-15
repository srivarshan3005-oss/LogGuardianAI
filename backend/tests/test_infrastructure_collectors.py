"""
Collector tests. No real Docker daemon, Kubernetes cluster, or live CI/CD
credentials are used or required — every 'connected' path is exercised
against a mock of the underlying SDK/HTTP client, and every 'unavailable'
path is exercised by pointing at something genuinely unreachable (an
invalid unix socket path, an unroutable host) so the collector's own
exception handling is what's under test, not a hand-rolled fake.
"""
import uuid

import httpx
import pytest
import respx

from app.models import InfrastructureConnection
from app.services.infrastructure import cicd_collector, docker_collector, kubernetes_collector


def _conn(connection_type: str, config: dict | None = None, org_id: str = "ORG-test") -> InfrastructureConnection:
    return InfrastructureConnection(
        id=f"INF-{uuid.uuid4().hex[:8]}", organization_id=org_id, name="test",
        connection_type=connection_type, config=config or {}, enabled=True,
    )


# ---------------------------------------------------------------------------
# Docker — genuinely unreachable socket (no mocking needed for "unavailable")
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_docker_check_connection_unavailable_when_daemon_unreachable():
    conn = _conn("docker", config={"base_url": "unix:///tmp/definitely-not-a-real-docker-socket.sock"})
    result = await docker_collector.check_connection(conn)
    assert result["status"] == "unavailable"
    assert result["detail"]


@pytest.mark.asyncio
async def test_docker_collect_unavailable_returns_empty_containers_not_fake_data():
    conn = _conn("docker", config={"base_url": "unix:///tmp/definitely-not-a-real-docker-socket.sock"})
    result = await docker_collector.collect(conn)
    assert result["status"] == "unavailable"
    assert result["containers"] == []


@pytest.mark.asyncio
async def test_docker_collect_detects_restart_loop_and_unhealthy(monkeypatch):
    """Mocks the docker-py client itself (not the collector's own logic) so
    the risk-detection branches (restart loop, unhealthy) are exercised
    against realistic docker-py container attrs."""

    class _FakeContainer:
        def __init__(self, name, restart_count, health, status="running"):
            self.short_id = "abc123"
            self.name = name
            self.status = status
            self.attrs = {
                "State": {"StartedAt": "2026-01-01T00:00:00.000000000Z",
                          "Health": {"Status": health} if health else {}},
                "RestartCount": restart_count,
                "Config": {"Image": "myapp:latest"},
                "NetworkSettings": {"Ports": {}, "Networks": {"bridge": {}}},
            }

        def stats(self, stream=False):
            raise RuntimeError("stats unavailable in this fake")

    class _FakeContainers:
        def list(self, all=True):
            return [
                _FakeContainer("web-restart-loop", restart_count=9, health=None),
                _FakeContainer("api-unhealthy", restart_count=0, health="unhealthy"),
                _FakeContainer("worker-fine", restart_count=1, health="healthy"),
            ]

    class _FakeClient:
        def ping(self):
            return True

        containers = _FakeContainers()

    monkeypatch.setattr(docker_collector, "_client_for", lambda conn: _FakeClient())

    conn = _conn("docker")
    result = await docker_collector.collect(conn)
    assert result["status"] == "connected"
    assert len(result["containers"]) == 3
    risk_types = {r["type"] for r in result["risks"]}
    assert "restart_loop" in risk_types
    assert "unhealthy_container" in risk_types


# ---------------------------------------------------------------------------
# Kubernetes
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_kubernetes_check_connection_unavailable_when_unreachable():
    conn = _conn("kubernetes", config={"api_server": "https://127.0.0.1:1"})  # nothing listens on port 1
    result = await kubernetes_collector.check_connection(conn)
    assert result["status"] == "unavailable"


@pytest.mark.asyncio
async def test_kubernetes_check_connection_invalid_when_misconfigured():
    conn = _conn("kubernetes", config={})  # no api_server, no kubeconfig
    result = await kubernetes_collector.check_connection(conn)
    assert result["status"] == "invalid"


@pytest.mark.asyncio
async def test_kubernetes_collect_unavailable_returns_no_namespaces():
    conn = _conn("kubernetes", config={"api_server": "https://127.0.0.1:1"})
    result = await kubernetes_collector.collect(conn)
    assert result["status"] == "unavailable"
    assert result["namespaces"] == []


@pytest.mark.asyncio
async def test_kubernetes_collect_detects_crashloopbackoff(monkeypatch):
    class _Waiting:
        def __init__(self, reason):
            self.reason = reason

    class _State:
        def __init__(self, waiting=None):
            self.waiting = waiting

    class _ContainerStatus:
        def __init__(self, restart_count, ready, waiting_reason=None):
            self.restart_count = restart_count
            self.ready = ready
            self.state = _State(_Waiting(waiting_reason)) if waiting_reason else _State(None)

    class _PodStatus:
        def __init__(self, phase, container_statuses, start_time=None):
            self.phase = phase
            self.container_statuses = container_statuses
            self.start_time = start_time

    class _Meta:
        def __init__(self, name, namespace):
            self.name = name
            self.namespace = namespace

    class _Spec:
        node_name = "node-1"

    class _Pod:
        def __init__(self, name, namespace, phase, container_statuses):
            self.metadata = _Meta(name, namespace)
            self.spec = _Spec()
            self.status = _PodStatus(phase, container_statuses)

    class _PodList:
        items = [
            _Pod("crashy", "default", "Running", [_ContainerStatus(3, False, "CrashLoopBackOff")]),
            _Pod("healthy", "default", "Running", [_ContainerStatus(0, True)]),
        ]

    class _DeployList:
        items = []

    class _FakeCore:
        def list_pod_for_all_namespaces(self, **kwargs):
            return _PodList()

    class _FakeApps:
        def list_deployment_for_all_namespaces(self, **kwargs):
            return _DeployList()

    monkeypatch.setattr(kubernetes_collector, "_api_clients_for", lambda conn: (_FakeCore(), _FakeApps()))

    conn = _conn("kubernetes", config={"api_server": "https://example.invalid"})
    result = await kubernetes_collector.collect(conn)
    assert result["status"] == "connected"
    risk_types = {r["type"] for r in result["risks"]}
    assert "crash_loop_backoff" in risk_types


# ---------------------------------------------------------------------------
# CI/CD: GitHub Actions, GitLab CI, Jenkins — mocked HTTP via respx
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_github_actions_check_connection_missing_config_is_invalid():
    conn = _conn("github_actions", config={})
    result = await cicd_collector.check_connection(conn)
    assert result["status"] == "invalid"


@pytest.mark.asyncio
@respx.mock
async def test_github_actions_check_connection_connected():
    respx.get("https://api.github.com/repos/acme/widgets/actions/runs?per_page=1").mock(
        return_value=httpx.Response(200, json={"workflow_runs": []})
    )
    conn = _conn("github_actions", config={"owner": "acme", "repo": "widgets"})
    result = await cicd_collector.check_connection(conn)
    assert result["status"] == "connected"


@pytest.mark.asyncio
@respx.mock
async def test_github_actions_check_connection_unavailable_on_network_error():
    respx.get("https://api.github.com/repos/acme/widgets/actions/runs?per_page=1").mock(
        side_effect=httpx.ConnectError("boom")
    )
    conn = _conn("github_actions", config={"owner": "acme", "repo": "widgets"})
    result = await cicd_collector.check_connection(conn)
    assert result["status"] == "unavailable"


@pytest.mark.asyncio
@respx.mock
async def test_github_actions_collect_parses_runs():
    respx.get("https://api.github.com/repos/acme/widgets/actions/runs?per_page=20").mock(
        return_value=httpx.Response(200, json={"workflow_runs": [
            {"id": 1, "name": "CI", "status": "completed", "conclusion": "failure",
             "head_branch": "main", "head_sha": "abc123", "actor": {"login": "dev"},
             "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:05:00Z",
             "run_started_at": "2026-01-01T00:00:00Z", "html_url": "https://github.com/x"},
        ]})
    )
    conn = _conn("github_actions", config={"owner": "acme", "repo": "widgets"})
    result = await cicd_collector.collect(conn)
    assert result["status"] == "connected"
    assert len(result["runs"]) == 1
    assert result["runs"][0]["conclusion"] == "failure"


@pytest.mark.asyncio
@respx.mock
async def test_gitlab_check_connection_invalid_token():
    respx.get("https://gitlab.com/api/v4/projects/123/pipelines?per_page=1").mock(
        return_value=httpx.Response(401)
    )
    conn = _conn("gitlab_ci", config={"project_id": "123"})
    result = await cicd_collector.check_connection(conn)
    assert result["status"] == "invalid"


@pytest.mark.asyncio
async def test_jenkins_missing_base_url_is_invalid():
    conn = _conn("jenkins", config={})
    result = await cicd_collector.check_connection(conn)
    assert result["status"] == "invalid"


@pytest.mark.asyncio
@respx.mock
async def test_jenkins_collect_skips_unreachable_job_without_failing_whole_collection():
    respx.get("https://jenkins.local/job/build-a/lastBuild/api/json").mock(
        return_value=httpx.Response(200, json={"number": 42, "building": False, "result": "SUCCESS",
                                                 "duration": 1234, "timestamp": 1700000000000,
                                                 "url": "https://jenkins.local/job/build-a/42/"})
    )
    respx.get("https://jenkins.local/job/build-b/lastBuild/api/json").mock(return_value=httpx.Response(404))

    conn = _conn("jenkins", config={"base_url": "https://jenkins.local", "job_names": ["build-a", "build-b"]})
    result = await cicd_collector.collect(conn)
    assert result["status"] == "connected"
    assert len(result["runs"]) == 1
    assert result["runs"][0]["job"] == "build-a"
    assert result["runs"][0]["status"] == "success"
