"""Focused tests for M9 orchestration and workflow-definition guardrails."""
from app.services.multi_agent import AGENT_NAMES, MAX_AGENTS_PER_RUN, PlannerAgent, AgentCoordinator
from app.services.workflow_engine import order_workflow_steps, validate_workflow_definition


def test_planner_uses_only_registered_specialists_and_is_bounded():
    plan = PlannerAgent().plan("security vulnerability and performance latency and incident reliability")
    assert 1 <= len(plan) <= MAX_AGENTS_PER_RUN
    assert all(step["agent"] in AGENT_NAMES for step in plan)
    assert len({step["agent"] for step in plan}) == len(plan)


def test_coordinator_deduplicates_agent_messages():
    plan = [{"agent": "security", "order": 0}, {"agent": "security", "order": 1}, {"agent": "incident", "order": 2}]
    assert [item["agent"] for item in AgentCoordinator._dedupe_plan(plan)] == ["security", "incident"]


def test_workflow_topological_order_respects_dependencies():
    steps = [
        {"id": "third", "type": "notification", "depends_on": ["second"]},
        {"id": "first", "type": "notification", "depends_on": []},
        {"id": "second", "type": "notification", "depends_on": ["first"]},
    ]
    ordered = order_workflow_steps(steps)
    ids = [step["id"] for step in ordered]
    assert ids.index("first") < ids.index("second") < ids.index("third")


def test_workflow_validation_rejects_cycles_and_unknown_dependencies():
    cyclic = [
        {"id": "a", "type": "notification", "depends_on": ["b"]},
        {"id": "b", "type": "notification", "depends_on": ["a"]},
    ]
    errors = validate_workflow_definition(cyclic, "manual", {})
    assert any("acyclic" in error for error in errors)

    unknown = [{"id": "a", "type": "notification", "depends_on": ["missing"]}]
    errors = validate_workflow_definition(unknown, "manual", {})
    assert any("unknown dependency" in error for error in errors)


def test_workflow_validation_bounds_steps_and_retry_budget():
    too_many = [{"id": str(i), "type": "notification", "depends_on": []} for i in range(51)]
    assert any("50 steps" in error for error in validate_workflow_definition(too_many, "manual", {}))
    invalid_retry = [{"id": "a", "type": "notification", "max_attempts": 99, "depends_on": []}]
    assert any("max_attempts" in error for error in validate_workflow_definition(invalid_retry, "manual", {}))


def test_workflow_validation_rejects_malformed_dependency_type():
    malformed = [{"id": "a", "type": "notification", "depends_on": 17}]
    errors = validate_workflow_definition(malformed, "manual", {})
    assert any("depends_on must be a list" in error for error in errors)
