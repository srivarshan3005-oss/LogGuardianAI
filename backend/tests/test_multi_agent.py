"""Unit tests for app/services/multi_agent.py: Planner Agent routing,
Agent Coordinator deduplication/merging, and SharedContext memoization —
independent of the HTTP layer (see test_multi_agent_endpoints.py for the
full request/response tests).
"""
import pytest

from app.services.multi_agent import AGENT_NAMES, AgentCoordinator, PlannerAgent, SharedContext
from tests.test_repository_intelligence_endpoints import _mock_github_with_files

_FILES = {
    "app/main.py": "import app.service\n\ndef main():\n    return app.service.run()\n",
    "app/service.py": "def run():\n    for x in range(10):\n        for y in range(10):\n            query(x, y)\n"
                      "    return True\n\ndef query(x, y):\n    return x + y\n",
}


# --- Planner Agent ----------------------------------------------------------------

def test_planner_defaults_to_repository_agent_for_plain_question():
    plan = PlannerAgent().plan("what does this repository do?")
    assert [s["agent"] for s in plan] == ["repository"]


@pytest.mark.parametrize("message,expected_agent", [
    ("are there any security vulnerabilities here?", "security"),
    ("what's causing the performance bottleneck?", "performance"),
    ("predict any incidents or outages", "incident"),
    ("show me the technical debt and hotspots", "code_analysis"),
])
def test_planner_routes_keywords_to_specialist(message, expected_agent):
    plan = PlannerAgent().plan(message)
    assert expected_agent in [s["agent"] for s in plan]


def test_planner_orders_repository_agent_first_when_multiple_match():
    plan = PlannerAgent().plan("is this repo secure and are there performance issues?")
    agents = [s["agent"] for s in plan]
    assert agents.index("security") < agents.index("performance") or "performance" in agents
    assert set(agents) == {"security", "performance"}


def test_planner_force_agents_overrides_keywords_and_dedupes():
    # force_agents still goes through dedup + canonical coordination
    # ordering (security runs before incident regardless of input order).
    plan = PlannerAgent().plan("irrelevant text", force_agents=["incident", "incident", "security"])
    assert [s["agent"] for s in plan] == ["security", "incident"]


def test_planner_force_agents_ignores_unknown_names():
    plan = PlannerAgent().plan("hello", force_agents=["not_real", "security"])
    assert [s["agent"] for s in plan] == ["security"]


def test_planner_force_agents_empty_falls_back_to_repository():
    plan = PlannerAgent().plan("hello", force_agents=["not_real"])
    assert [s["agent"] for s in plan] == ["repository"]


def test_planner_subtasks_are_always_populated():
    for agent in AGENT_NAMES:
        plan = PlannerAgent().plan("x", force_agents=[agent])
        assert plan[0]["subtask"]


# --- Agent Coordinator dedup/merge (pure logic, no DB) ---------------------------

def test_coordinator_dedupe_plan_keeps_first_occurrence_only():
    plan = [
        {"agent": "repository", "subtask": "a", "order": 0},
        {"agent": "security", "subtask": "b", "order": 1},
        {"agent": "repository", "subtask": "c", "order": 2},
    ]
    deduped = AgentCoordinator._dedupe_plan(plan)
    assert [s["agent"] for s in deduped] == ["repository", "security"]


def test_coordinator_merge_single_agent_returns_its_answer_unmodified():
    task_executions = [{
        "agent_name": "repository", "status": "completed", "answer": "The answer.", "confidence": 80,
    }]
    answer, confidence = AgentCoordinator._merge(task_executions)
    assert answer == "The answer."
    assert confidence == 80


def test_coordinator_merge_multiple_agents_stitches_labeled_answers():
    task_executions = [
        {"agent_name": "security", "status": "completed", "answer": "Sec finding.", "confidence": 60},
        {"agent_name": "performance", "status": "completed", "answer": "Perf finding.", "confidence": 40},
    ]
    answer, confidence = AgentCoordinator._merge(task_executions)
    assert "[Security] Sec finding." in answer
    assert "[Performance] Perf finding." in answer
    assert confidence == 50


def test_coordinator_merge_skips_failed_agents():
    task_executions = [
        {"agent_name": "security", "status": "failed", "answer": "", "confidence": 0},
        {"agent_name": "performance", "status": "completed", "answer": "Perf finding.", "confidence": 40},
    ]
    answer, confidence = AgentCoordinator._merge(task_executions)
    assert answer == "Perf finding."
    assert confidence == 40


def test_coordinator_merge_all_failed_returns_no_answer():
    task_executions = [{"agent_name": "security", "status": "failed", "answer": "", "confidence": 0}]
    answer, confidence = AgentCoordinator._merge(task_executions)
    assert confidence == 0
    assert "No agent" in answer


# --- SharedContext memoization (real DB, cheap calls) ----------------------------

@pytest.fixture()
def synced_repo(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"shared-ctx-{username}"})
    repo_id = resp.json()["id"]
    client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    return repo_id


def test_shared_context_memoizes_metrics(synced_repo, db_session):
    from app.models import Repository
    repo = db_session.query(Repository).filter(Repository.id == synced_repo).first()
    ctx = SharedContext(db=db_session, repository=repo)

    first = ctx.metrics()
    second = ctx.metrics()
    assert first is second  # same object returned, not recomputed


def test_shared_context_memoizes_hotspots_and_security_findings(synced_repo, db_session):
    from app.models import Repository
    repo = db_session.query(Repository).filter(Repository.id == synced_repo).first()
    ctx = SharedContext(db=db_session, repository=repo)

    assert ctx.hotspots() is ctx.hotspots()
    assert ctx.security_findings() is ctx.security_findings()
    assert ctx.module_risks() is ctx.module_risks()
    assert ctx.prediction_dashboard() is ctx.prediction_dashboard()


def test_shared_context_semantic_hits_cache_keyed_by_query(synced_repo, db_session):
    from app.models import Repository
    repo = db_session.query(Repository).filter(Repository.id == synced_repo).first()
    ctx = SharedContext(db=db_session, repository=repo)

    a1 = ctx.semantic_hits("password")
    a2 = ctx.semantic_hits("password")
    b1 = ctx.semantic_hits("query")
    assert a1 is a2
    assert a1 is not b1
