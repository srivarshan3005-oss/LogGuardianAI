"""Tests for the Infrastructure Agent's integration into the existing
Multi-Agent Framework: PlannerAgent keyword routing, and the full
Coordinator/HTTP path via /agents/ask with force_agents=["infrastructure"].
Uses connections pointed at unreachable targets (no real Docker/Kubernetes
required) so the agent's 'no connections' / 'unavailable' answer paths are
exercised for real."""
import pytest

from app.services.multi_agent import AGENT_NAMES, PlannerAgent
from tests.test_multi_agent_endpoints import _FILES, agents_repo  # noqa: F401
from tests.test_repository_intelligence_endpoints import _mock_github_with_files


def test_infrastructure_is_a_registered_agent():
    assert "infrastructure" in AGENT_NAMES


@pytest.mark.parametrize("message", [
    "what deployments happened recently?",
    "which containers restarted?",
    "why did the kubernetes pod crashloop?",
    "is the ci/cd pipeline failing?",
    "any docker restart loops?",
])
def test_planner_routes_infrastructure_keywords(message):
    plan = PlannerAgent().plan(message)
    assert "infrastructure" in [s["agent"] for s in plan]


def test_planner_orders_infrastructure_last():
    plan = PlannerAgent().plan(
        "is this repo secure and what's the deployment/container status?",
        force_agents=["infrastructure", "security"],
    )
    agents = [s["agent"] for s in plan]
    assert agents == ["security", "infrastructure"]


def test_ask_agents_force_infrastructure_with_no_connections(client, agents_repo):
    """No infrastructure connections configured for this org at all — the
    agent must answer clearly rather than fabricate infrastructure state."""
    repo_id, headers = agents_repo
    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                        json={"message": "what is the infrastructure status?", "force_agents": ["infrastructure"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["agents_used"] == ["infrastructure"]
    assert body["status"] == "completed"
    assert "no infrastructure connections" in body["answer"].lower()


def test_ask_agents_force_infrastructure_with_unreachable_connection(client, agents_repo, admin_headers, db_session):
    """A connection exists but points at something unreachable — the agent
    must report 'unavailable', not claim a healthy or fabricated state."""
    repo_id, headers = agents_repo

    # Create the connection as an org admin so it lands in the same
    # organization as agents_repo's user (both use the default org).
    admin_hdrs, _ = admin_headers
    created = client.post("/api/infrastructure/connections", headers=admin_hdrs,
                           json={"name": "unreachable docker", "connection_type": "docker",
                                 "config": {"base_url": "unix:///tmp/not-a-real-docker.sock"}})
    assert created.status_code == 201, created.text

    resp = client.post(f"/api/repositories/{repo_id}/agents/ask", headers=headers,
                        json={"message": "infra status", "force_agents": ["infrastructure"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["agents_used"] == ["infrastructure"]
    output = body["task_status"] if "task_status" in body else None
    assert "unavailable" in body["answer"].lower() or "not currently reachable" in body["answer"].lower()
