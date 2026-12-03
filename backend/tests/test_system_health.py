"""
Tests for real System Health metrics (GET /api/health/system and
app/services/system_health.py). Asserts these are genuine measurements —
not random.uniform() mock values — and that the hardcoded fake service list
(payment-gateway / order-service / inventory-service) is gone for good.
"""
from unittest.mock import patch

from app.services import system_health


def test_get_resource_usage_returns_plausible_real_values():
    usage = system_health.get_resource_usage()
    assert 0.0 <= usage["cpu_pct"] <= 100.0
    assert 0.0 <= usage["memory_pct"] <= 100.0
    assert 0.0 <= usage["disk_pct"] <= 100.0
    assert usage["memory_used_mb"] > 0
    assert usage["memory_total_mb"] >= usage["memory_used_mb"]
    assert usage["disk_used_gb"] > 0
    assert usage["disk_total_gb"] >= usage["disk_used_gb"]


def test_get_process_uptime_seconds_is_real_and_monotonic():
    first = system_health.get_process_uptime_seconds()
    assert first >= 0
    second = system_health.get_process_uptime_seconds()
    assert second >= first


def test_record_and_average_request_latency():
    system_health._recent_latencies_ms.clear()
    assert system_health.get_average_api_latency_ms() is None

    system_health.record_request_latency_ms(10.0)
    system_health.record_request_latency_ms(20.0)
    system_health.record_request_latency_ms(30.0)

    assert system_health.get_average_api_latency_ms() == 20.0


def test_check_database_healthy(db_session):
    result = system_health.check_database(db_session)
    assert result["name"] == "database"
    assert result["status"] in ("healthy", "degraded")
    assert isinstance(result["latency_ms"], float)
    assert result["latency_ms"] >= 0


def test_check_database_handles_failure_safely(db_session):
    """A DB failure must be reported, not raised, and must never leak the
    connection string, credentials, or a raw stack trace to the caller."""
    with patch.object(db_session, "execute", side_effect=RuntimeError("connection refused")):
        result = system_health.check_database(db_session)

    assert result["status"] == "unhealthy"
    assert result["latency_ms"] is None
    # Only the exception class name is surfaced, never the raw message
    # (which could contain a DSN/password in some drivers).
    assert result["detail"] == "RuntimeError"
    assert "connection refused" not in str(result)
    assert "postgresql" not in str(result).lower()


def test_check_ai_providers_reflects_real_configuration():
    results = system_health.check_ai_providers()
    names = {r["name"] for r in results}
    assert names == {"ai-provider-claude", "ai-provider-openai", "ai-provider-gemini", "ai-provider-heuristic"}
    # heuristic requires no API key and is always available.
    heuristic = next(r for r in results if r["name"] == "ai-provider-heuristic")
    assert heuristic["status"] == "healthy"
    for r in results:
        assert r["status"] in ("healthy", "not_configured")
        # Never leak an API key in the detail string.
        assert "sk-" not in (r["detail"] or "")
        assert "key=" not in (r["detail"] or "")


def test_check_workflow_scheduler_reports_real_config_state():
    result = system_health.check_workflow_scheduler()
    assert result["name"] == "workflow-scheduler"
    assert result["status"] in ("healthy", "disabled")


def test_check_rate_limiter_reports_real_config_state():
    result = system_health.check_rate_limiter()
    assert result["name"] == "rate-limiter"
    assert result["status"] in ("healthy", "disabled")


def test_get_services_never_contains_old_fake_services(db_session):
    services = system_health.get_services(db_session)
    names = {s["name"] for s in services}
    fake_names = {"payment-gateway", "order-service", "inventory-service", "api-gateway", "auth-service", "database-primary"}
    assert names.isdisjoint(fake_names)
    # Every service reported is a real, verifiable component of this app.
    assert "database" in names
    assert "ai-provider-heuristic" in names
    assert "workflow-scheduler" in names
    assert "rate-limiter" in names


def test_get_system_health_full_shape(db_session):
    payload = system_health.get_system_health(db_session)
    for key in (
        "cpu_pct", "memory_pct", "memory_used_mb", "memory_total_mb",
        "disk_pct", "disk_used_gb", "disk_total_gb", "uptime_seconds",
        "api_latency_ms", "db_latency_ms", "db_status", "services",
    ):
        assert key in payload
    assert isinstance(payload["services"], list)
    assert len(payload["services"]) >= 4


class TestSystemHealthEndpoint:
    def test_requires_auth(self, client):
        resp = client.get("/api/health/system")
        assert resp.status_code == 401

    def test_returns_real_metrics_matching_schema(self, client, auth_headers):
        headers, _ = auth_headers
        resp = client.get("/api/health/system", headers=headers)
        assert resp.status_code == 200
        body = resp.json()

        assert 0.0 <= body["cpu_pct"] <= 100.0
        assert 0.0 <= body["memory_pct"] <= 100.0
        assert 0.0 <= body["disk_pct"] <= 100.0
        assert body["uptime_seconds"] >= 0
        assert body["db_status"] in ("healthy", "degraded", "unhealthy")
        assert isinstance(body["services"], list)

        service_names = {s["name"] for s in body["services"]}
        assert "database" in service_names
        assert {"payment-gateway", "order-service", "inventory-service"}.isdisjoint(service_names)

        for service in body["services"]:
            assert set(service.keys()) == {"name", "status", "latency_ms", "detail"}

    def test_two_consecutive_calls_are_not_hardcoded_random_noise(self, client, auth_headers):
        """Regression guard for the old random.uniform() mock: real host
        metrics for a short-lived, idle test process should be identical or
        near-identical across two immediate calls, not independently
        randomized every time."""
        headers, _ = auth_headers
        first = client.get("/api/health/system", headers=headers).json()
        second = client.get("/api/health/system", headers=headers).json()
        # Real memory/disk usage on the same machine milliseconds apart
        # cannot swing by more than a couple of percentage points; the old
        # mock's random.uniform(45, 80) / random.uniform(20, 55) ranges
        # would very likely violate this.
        assert abs(first["memory_pct"] - second["memory_pct"]) < 5
        assert abs(first["disk_pct"] - second["disk_pct"]) < 2

    def test_api_latency_reflects_recent_real_requests(self, client, auth_headers):
        headers, _ = auth_headers
        # Generate some real traffic so the rolling latency window is non-empty.
        for _ in range(3):
            client.get("/api/health", headers=headers)
        resp = client.get("/api/health/system", headers=headers)
        body = resp.json()
        assert body["api_latency_ms"] is None or body["api_latency_ms"] >= 0
