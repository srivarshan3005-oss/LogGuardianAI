"""Service-level tests for the Workflow Automation Engine
(app/services/workflow_engine.py). Runs execute_run() directly with
asyncio.run for deterministic (non-racy) assertions on step sequencing,
conditions, retries, and cancellation; test_workflow_endpoints.py covers
the HTTP surface end-to-end."""
import asyncio

import pytest

from app.models import Workflow, WorkflowRun, WorkflowStepRun
from app.services import workflow_engine
from tests.test_repository_intelligence_endpoints import _mock_github_with_files

_FILES = {
    "app/main.py": "import app.service\n\ndef main():\n    return app.service.run()\n",
    "app/service.py": "# Runs the core workflow\ndef run():\n    return validate_password('x')\n\n"
                      "def validate_password(pw):\n    api_key = 'sk-hardcoded12345'\n    return len(pw) > 8\n",
}


@pytest.fixture()
def wf_repo(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"wf-engine-repo-{username}"})
    repo_id = resp.json()["id"]
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.json()["last_sync_status"] == "ok"
    return repo_id, headers


def _make_workflow(db_session, repo_id, steps, trigger_type="manual", trigger_config=None, is_active=True):
    wf = Workflow(
        repository_id=repo_id, name="test-workflow", steps=steps,
        trigger_type=trigger_type, trigger_config=trigger_config or {}, is_active=is_active,
    )
    db_session.add(wf)
    db_session.commit()
    db_session.refresh(wf)
    return wf


def _run_and_wait(db_session, wf):
    run = WorkflowRun(workflow_id=wf.id, repository_id=wf.repository_id, trigger_type="manual", status="pending")
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)
    asyncio.run(workflow_engine.execute_run(run.id))
    db_session.expire_all()
    return db_session.query(WorkflowRun).filter(WorkflowRun.id == run.id).first()


# --- Step handlers ------------------------------------------------------------

def test_repository_analysis_step_reuses_health_service(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "repository_analysis", "config": {}},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "completed"
    steps = db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).all()
    assert len(steps) == 1
    assert steps[0].status == "completed"
    assert "quality_score" in steps[0].output


def test_source_search_step_finds_indexed_content(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "source_search", "config": {"query": "validate_password"}},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "completed"
    step = db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).first()
    assert step.output["result_count"] >= 1


def test_source_search_step_requires_query(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "source_search", "config": {}},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "failed"
    step = db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).first()
    assert step.status == "failed"
    assert "query" in step.error


def test_security_analysis_step_reuses_incident_prediction_service(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "security_analysis", "config": {}},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "completed"
    step = db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).first()
    # the fixture's service.py hardcodes an api_key — the existing security
    # pattern scan (incident_prediction.security_findings) should catch it.
    assert step.output["finding_count"] >= 1


def test_notification_step_writes_audit_log(db_session, wf_repo):
    from app.models import AuditLog
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "notification", "config": {"message": "hello team", "severity": "warning"}},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "completed"
    logs = db_session.query(AuditLog).filter(AuditLog.action == "workflow.notification").all()
    assert any(l.details.get("message") == "hello team" for l in logs)


def test_unknown_step_type_fails_the_step_and_stops_by_default(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "not_a_real_type", "config": {}},
        {"id": "s2", "type": "notification", "config": {"message": "should not run"}},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "failed"
    steps = db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).order_by(WorkflowStepRun.sequence).all()
    assert steps[0].status == "failed"
    assert len(steps) == 1  # s2 never ran


# --- Conditions / input-output passing -----------------------------------------

def test_config_ref_passes_output_between_steps(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "health", "type": "repository_health", "config": {}},
        {"id": "notify", "type": "notification",
         "config": {"message": "${steps.health.output.grade}"}},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "completed"
    steps = {s.step_id: s for s in db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).all()}
    assert steps["notify"].input["message"] == steps["health"].output["grade"]


def test_condition_skips_step_when_not_met(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "health", "type": "repository_health", "config": {}},
        {
            "id": "notify", "type": "notification", "config": {"message": "risky"},
            "condition": {"field": "steps.health.output.score", "operator": "<", "value": -1},
        },
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "completed"
    steps = {s.step_id: s for s in db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).all()}
    assert steps["notify"].status == "skipped"


def test_condition_runs_step_when_met(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "health", "type": "repository_health", "config": {}},
        {
            "id": "notify", "type": "notification", "config": {"message": "ok"},
            "condition": {"field": "steps.health.output.score", "operator": ">=", "value": 0},
        },
    ])
    run = _run_and_wait(db_session, wf)
    steps = {s.step_id: s for s in db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).all()}
    assert steps["notify"].status == "completed"


def test_evaluate_condition_operators():
    ctx = {"steps": {"a": {"output": {"score": 42, "tags": ["x", "y"]}}}}
    assert workflow_engine.evaluate_condition({"field": "steps.a.output.score", "operator": ">=", "value": 42}, ctx)
    assert not workflow_engine.evaluate_condition({"field": "steps.a.output.score", "operator": ">", "value": 42}, ctx)
    assert workflow_engine.evaluate_condition({"field": "steps.a.output.tags", "operator": "contains", "value": "x"}, ctx)
    assert workflow_engine.evaluate_condition(None, ctx) is True


# --- on_failure: stop vs continue ----------------------------------------------

def test_on_failure_continue_lets_later_steps_run(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "source_search", "config": {}, "on_failure": "continue"},  # missing query -> fails
        {"id": "s2", "type": "notification", "config": {"message": "still ran"}},
    ])
    run = _run_and_wait(db_session, wf)
    # on_failure=continue means this step's failure is not allowed to block
    # the rest of the workflow, so the overall run still completes.
    assert run.status == "completed"
    steps = {s.step_id: s for s in db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).all()}
    assert steps["s1"].status == "failed"  # the failure is still recorded in step history...
    assert steps["s2"].status == "completed"  # ...but on_failure=continue let s2 execute anyway


def test_on_failure_stop_halts_remaining_steps(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "source_search", "config": {}},  # default on_failure=stop
        {"id": "s2", "type": "notification", "config": {"message": "never runs"}},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "failed"
    steps = db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).all()
    assert len(steps) == 1


# --- Retries --------------------------------------------------------------------

def test_retry_exhausts_max_attempts_then_fails(db_session, wf_repo, monkeypatch):
    repo_id, _ = wf_repo
    calls = {"n": 0}

    def flaky_handler(db, repo, config, context):
        calls["n"] += 1
        raise RuntimeError("simulated transient failure")

    monkeypatch.setitem(workflow_engine.STEP_HANDLERS, "flaky", flaky_handler)
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "flaky", "config": {}, "max_attempts": 3, "retry_delay_seconds": 0},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "failed"
    assert calls["n"] == 3
    step = db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).first()
    assert step.attempts == 3
    assert step.status == "failed"


def test_retry_succeeds_before_exhausting_attempts(db_session, wf_repo, monkeypatch):
    repo_id, _ = wf_repo
    calls = {"n": 0}

    def flaky_then_ok(db, repo, config, context):
        calls["n"] += 1
        if calls["n"] < 2:
            raise RuntimeError("simulated transient failure")
        return {"ok": True}

    monkeypatch.setitem(workflow_engine.STEP_HANDLERS, "flaky_ok", flaky_then_ok)
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "flaky_ok", "config": {}, "max_attempts": 3, "retry_delay_seconds": 0},
    ])
    run = _run_and_wait(db_session, wf)
    assert run.status == "completed"
    assert calls["n"] == 2
    step = db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).first()
    assert step.attempts == 2
    assert step.output == {"ok": True}


# --- Cancellation -----------------------------------------------------------------

def test_cancel_requested_stops_before_next_step(db_session, wf_repo):
    repo_id, _ = wf_repo
    wf = _make_workflow(db_session, repo_id, [
        {"id": "s1", "type": "notification", "config": {"message": "first"}},
        {"id": "s2", "type": "notification", "config": {"message": "second"}},
    ])
    run = WorkflowRun(workflow_id=wf.id, repository_id=wf.repository_id, trigger_type="manual", status="pending")
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)

    # Simulate a cancel request arriving after step 1 starts by monkeypatching
    # the first step's handler to flip the flag mid-execution.
    original = workflow_engine.STEP_HANDLERS["notification"]

    def cancel_after_first(db, repo, config, context):
        result = original(db, repo, config, context)
        r = db.query(WorkflowRun).filter(WorkflowRun.id == run.id).first()
        r.cancel_requested = True
        db.commit()
        return result

    workflow_engine.STEP_HANDLERS["notification"] = cancel_after_first
    try:
        asyncio.run(workflow_engine.execute_run(run.id))
    finally:
        workflow_engine.STEP_HANDLERS["notification"] = original

    db_session.expire_all()
    finished = db_session.query(WorkflowRun).filter(WorkflowRun.id == run.id).first()
    assert finished.status == "cancelled"
    steps = db_session.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run.id).all()
    assert len(steps) == 1  # s2 never started


# --- Validation -----------------------------------------------------------------

def test_validate_workflow_definition_rejects_unknown_step_type():
    errors = workflow_engine.validate_workflow_definition(
        [{"id": "s1", "type": "not_real"}], "manual", {},
    )
    assert any("unknown type" in e for e in errors)


def test_validate_workflow_definition_rejects_duplicate_step_ids():
    errors = workflow_engine.validate_workflow_definition(
        [{"id": "s1", "type": "notification"}, {"id": "s1", "type": "notification"}], "manual", {},
    )
    assert any("duplicate id" in e for e in errors)


def test_validate_workflow_definition_requires_scheduled_interval():
    errors = workflow_engine.validate_workflow_definition(
        [{"id": "s1", "type": "notification"}], "scheduled", {},
    )
    assert any("interval_minutes" in e for e in errors)


def test_validate_workflow_definition_accepts_valid_definition():
    errors = workflow_engine.validate_workflow_definition(
        [{"id": "s1", "type": "notification", "config": {"message": "hi"}}], "manual", {},
    )
    assert errors == []


# --- Trigger dispatch --------------------------------------------------------------

def test_fire_event_triggers_only_starts_matching_active_workflows(db_session, wf_repo):
    from app.models import Repository
    repo_id, _ = wf_repo
    repo = db_session.query(Repository).filter(Repository.id == repo_id).first()

    matching = _make_workflow(db_session, repo_id, [{"id": "s1", "type": "notification", "config": {"message": "m"}}],
                               trigger_type="repository_sync")
    other_trigger = _make_workflow(db_session, repo_id, [{"id": "s1", "type": "notification", "config": {"message": "m"}}],
                                    trigger_type="commit")
    inactive = _make_workflow(db_session, repo_id, [{"id": "s1", "type": "notification", "config": {"message": "m"}}],
                               trigger_type="repository_sync", is_active=False)

    started = workflow_engine.fire_event_triggers(db_session, repo, "repository_sync")
    started_workflow_ids = {r.workflow_id for r in started}
    assert matching.id in started_workflow_ids
    assert other_trigger.id not in started_workflow_ids
    assert inactive.id not in started_workflow_ids


def test_check_due_schedules_runs_and_reschedules(db_session, wf_repo):
    from datetime import datetime, timedelta
    repo_id, _ = wf_repo
    wf = _make_workflow(
        db_session, repo_id, [{"id": "s1", "type": "notification", "config": {"message": "scheduled"}}],
        trigger_type="scheduled", trigger_config={"interval_minutes": 30},
    )
    wf.schedule_enabled = True
    wf.schedule_next_run_at = datetime.utcnow() - timedelta(minutes=1)  # already due
    db_session.add(wf)
    db_session.commit()

    started = workflow_engine.check_due_schedules(db_session)
    assert any(r.workflow_id == wf.id for r in started)

    db_session.expire_all()
    refreshed = db_session.query(Workflow).filter(Workflow.id == wf.id).first()
    assert refreshed.schedule_next_run_at > datetime.utcnow()


def test_check_metric_triggers_respects_cooldown(db_session, wf_repo):
    from datetime import datetime
    repo_id, _ = wf_repo
    wf = _make_workflow(
        db_session, repo_id, [{"id": "s1", "type": "notification", "config": {"message": "risk"}}],
        trigger_type="incident_risk", trigger_config={"operator": ">=", "value": -1, "cooldown_minutes": 60},
    )
    # threshold of -1 is always satisfied (score is always >= 0), so this
    # should fire once...
    started = workflow_engine.check_metric_triggers(db_session)
    assert any(r.workflow_id == wf.id for r in started)

    # ...and then be suppressed by the cooldown on an immediate second check.
    started_again = workflow_engine.check_metric_triggers(db_session)
    assert not any(r.workflow_id == wf.id for r in started_again)
