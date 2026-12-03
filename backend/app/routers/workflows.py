"""API surface for the Workflow Automation Engine (see
app/services/workflow_engine.py). Every workflow step reuses an existing
Repository Intelligence service — this router only exposes CRUD,
validation, execution, history, and dashboard endpoints around that engine.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, Repository, Workflow, WorkflowRun
from app.routers.repositories import _get_repo_or_404
from app.schemas import (
    WorkflowCreateRequest, WorkflowDashboardSummaryOut, WorkflowNotificationOut, WorkflowOut,
    WorkflowRunDetailOut, WorkflowRunOut, WorkflowRunRequest, WorkflowUpdateRequest, WorkflowValidationResult,
)
from app.security import get_current_user_obj
from app.services import workflow_engine

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


def _get_workflow_or_404(workflow_id: str, db: Session, organization_id: str | None) -> Workflow:
    wf = db.query(Workflow).filter(
        Workflow.id == workflow_id, Workflow.organization_id == organization_id,
    ).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return wf


def _get_run_or_404(workflow_id: str, run_id: str, db: Session) -> WorkflowRun:
    run = db.query(WorkflowRun).filter(WorkflowRun.id == run_id, WorkflowRun.workflow_id == workflow_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    return run


def _workflow_out(wf: Workflow) -> WorkflowOut:
    return WorkflowOut(
        id=wf.id, repository_id=wf.repository_id, name=wf.name, description=wf.description or "",
        is_active=wf.is_active, steps=wf.steps or [], trigger_type=wf.trigger_type, trigger_config=wf.trigger_config or {},
        schedule_enabled=wf.schedule_enabled, schedule_next_run_at=wf.schedule_next_run_at,
        schedule_last_run_at=wf.schedule_last_run_at, schedule_last_run_status=wf.schedule_last_run_status,
        last_triggered_at=wf.last_triggered_at, created_at=wf.created_at, updated_at=wf.updated_at,
    )


def _run_out(run: WorkflowRun) -> WorkflowRunOut:
    return WorkflowRunOut(
        id=run.id, workflow_id=run.workflow_id, repository_id=run.repository_id, trigger_type=run.trigger_type,
        trigger_context=run.trigger_context or {}, status=run.status, error=run.error,
        cancel_requested=run.cancel_requested, started_at=run.started_at, completed_at=run.completed_at,
        created_at=run.created_at,
    )


def _sync_schedule_fields(wf: Workflow) -> None:
    """Keeps schedule_next_run_at consistent whenever the trigger/schedule
    configuration changes: scheduling only applies to trigger_type ==
    'scheduled', and turning it on (re)seeds the next run time."""
    if wf.trigger_type != "scheduled" or not wf.schedule_enabled:
        wf.schedule_next_run_at = None
        return
    interval = (wf.trigger_config or {}).get("interval_minutes", 60)
    if wf.schedule_next_run_at is None:
        wf.schedule_next_run_at = datetime.utcnow() + timedelta(minutes=interval)


# --- Static-path routes registered before /{workflow_id} to avoid FastAPI
# matching e.g. GET /dashboard/summary as workflow_id="dashboard". ---------

@router.get("/step-types")
def list_step_types(user=Depends(get_current_user_obj)):
    return {"step_types": workflow_engine.STEP_TYPES, "trigger_types": sorted(workflow_engine.VALID_TRIGGER_TYPES)}


# --- Workflow CRUD -------------------------------------------------------------

@router.post("", response_model=WorkflowOut, status_code=201)
def create_workflow(payload: WorkflowCreateRequest, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    _get_repo_or_404(payload.repository_id, db, user.organization_id)
    steps = [s.model_dump() for s in payload.steps]
    errors = workflow_engine.validate_workflow_definition(steps, payload.trigger_type, payload.trigger_config)
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    wf = Workflow(
        organization_id=user.organization_id, repository_id=payload.repository_id, created_by=user.id,
        name=payload.name.strip(), description=(payload.description or "").strip(), is_active=payload.is_active,
        steps=steps, trigger_type=payload.trigger_type, trigger_config=payload.trigger_config or {},
        schedule_enabled=payload.schedule_enabled,
    )
    _sync_schedule_fields(wf)
    db.add(wf)
    db.commit()
    db.refresh(wf)
    return _workflow_out(wf)


@router.get("", response_model=list[WorkflowOut])
def list_workflows(
    repository_id: str | None = None, is_active: bool | None = None,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    query = db.query(Workflow).filter(Workflow.organization_id == user.organization_id)
    if repository_id:
        query = query.filter(Workflow.repository_id == repository_id)
    if is_active is not None:
        query = query.filter(Workflow.is_active.is_(is_active))
    return [_workflow_out(wf) for wf in query.order_by(Workflow.updated_at.desc()).all()]


@router.get("/{workflow_id}", response_model=WorkflowOut)
def get_workflow(workflow_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return _workflow_out(_get_workflow_or_404(workflow_id, db, user.organization_id))


@router.put("/{workflow_id}", response_model=WorkflowOut)
def update_workflow(
    workflow_id: str, payload: WorkflowUpdateRequest,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    wf = _get_workflow_or_404(workflow_id, db, user.organization_id)

    new_steps = [s.model_dump() for s in payload.steps] if payload.steps is not None else (wf.steps or [])
    new_trigger_type = payload.trigger_type if payload.trigger_type is not None else wf.trigger_type
    new_trigger_config = payload.trigger_config if payload.trigger_config is not None else (wf.trigger_config or {})
    errors = workflow_engine.validate_workflow_definition(new_steps, new_trigger_type, new_trigger_config)
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    if payload.name is not None:
        wf.name = payload.name.strip()
    if payload.description is not None:
        wf.description = payload.description.strip()
    if payload.steps is not None:
        wf.steps = new_steps
    if payload.trigger_type is not None:
        wf.trigger_type = new_trigger_type
    if payload.trigger_config is not None:
        wf.trigger_config = new_trigger_config
    if payload.is_active is not None:
        wf.is_active = payload.is_active
    if payload.schedule_enabled is not None:
        wf.schedule_enabled = payload.schedule_enabled

    _sync_schedule_fields(wf)
    wf.updated_at = datetime.utcnow()
    db.add(wf)
    db.commit()
    db.refresh(wf)
    return _workflow_out(wf)


@router.delete("/{workflow_id}", status_code=204)
def delete_workflow(workflow_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    wf = _get_workflow_or_404(workflow_id, db, user.organization_id)
    db.delete(wf)  # runs + step runs cascade-delete via ondelete=CASCADE
    db.commit()


@router.post("/{workflow_id}/duplicate", response_model=WorkflowOut, status_code=201)
def duplicate_workflow(workflow_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    wf = _get_workflow_or_404(workflow_id, db, user.organization_id)
    copy = Workflow(
        organization_id=wf.organization_id, repository_id=wf.repository_id, created_by=user.id,
        name=f"{wf.name} (copy)", description=wf.description, is_active=False, steps=wf.steps or [],
        trigger_type=wf.trigger_type, trigger_config=wf.trigger_config or {}, schedule_enabled=False,
    )
    db.add(copy)
    db.commit()
    db.refresh(copy)
    return _workflow_out(copy)


@router.post("/{workflow_id}/enable", response_model=WorkflowOut)
def enable_workflow(workflow_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    wf = _get_workflow_or_404(workflow_id, db, user.organization_id)
    wf.is_active = True
    _sync_schedule_fields(wf)
    wf.updated_at = datetime.utcnow()
    db.add(wf)
    db.commit()
    db.refresh(wf)
    return _workflow_out(wf)


@router.post("/{workflow_id}/disable", response_model=WorkflowOut)
def disable_workflow(workflow_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    wf = _get_workflow_or_404(workflow_id, db, user.organization_id)
    wf.is_active = False
    wf.updated_at = datetime.utcnow()
    db.add(wf)
    db.commit()
    db.refresh(wf)
    return _workflow_out(wf)


@router.post("/{workflow_id}/validate", response_model=WorkflowValidationResult)
def validate_workflow(workflow_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    wf = _get_workflow_or_404(workflow_id, db, user.organization_id)
    errors = workflow_engine.validate_workflow_definition(wf.steps or [], wf.trigger_type, wf.trigger_config or {})
    return WorkflowValidationResult(valid=not errors, errors=errors)


# --- Execution -------------------------------------------------------------------

@router.post("/{workflow_id}/run", response_model=WorkflowRunOut, status_code=201)
async def run_workflow(
    workflow_id: str, payload: WorkflowRunRequest | None = None,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    wf = _get_workflow_or_404(workflow_id, db, user.organization_id)
    if not wf.is_active:
        raise HTTPException(status_code=409, detail="Workflow is disabled — enable it before running.")
    errors = workflow_engine.validate_workflow_definition(wf.steps or [], wf.trigger_type, wf.trigger_config or {})
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    trigger_context = (payload.trigger_context if payload else None) or {}
    run = workflow_engine.start_run(db, wf, trigger_type="manual", trigger_context=trigger_context, user_id=user.id)
    return _run_out(run)


@router.get("/{workflow_id}/runs", response_model=list[WorkflowRunOut])
def list_workflow_runs(
    workflow_id: str, limit: int = Query(default=25, le=200),
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    _get_workflow_or_404(workflow_id, db, user.organization_id)
    runs = (
        db.query(WorkflowRun)
        .filter(WorkflowRun.workflow_id == workflow_id)
        .order_by(WorkflowRun.created_at.desc())
        .limit(limit)
        .all()
    )
    return [_run_out(r) for r in runs]


@router.get("/{workflow_id}/runs/{run_id}", response_model=WorkflowRunDetailOut)
def get_workflow_run(workflow_id: str, run_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    _get_workflow_or_404(workflow_id, db, user.organization_id)
    run = _get_run_or_404(workflow_id, run_id, db)
    return WorkflowRunDetailOut(**_run_out(run).model_dump(), steps=run.steps)


@router.post("/{workflow_id}/runs/{run_id}/cancel", response_model=WorkflowRunOut)
def cancel_workflow_run(workflow_id: str, run_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    _get_workflow_or_404(workflow_id, db, user.organization_id)
    run = _get_run_or_404(workflow_id, run_id, db)
    if run.status in workflow_engine.TERMINAL_RUN_STATUSES:
        raise HTTPException(status_code=409, detail=f"Run already {run.status}; cannot cancel.")
    run.cancel_requested = True
    db.add(run)
    db.commit()
    db.refresh(run)
    return _run_out(run)


# --- Dashboard & notifications -----------------------------------------------

@router.get("/dashboard/summary", response_model=WorkflowDashboardSummaryOut)
def workflow_dashboard(
    repository_id: str | None = None, db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    wf_query = db.query(Workflow).filter(Workflow.organization_id == user.organization_id)
    if repository_id:
        wf_query = wf_query.filter(Workflow.repository_id == repository_id)
    workflows = wf_query.all()
    workflow_ids = [w.id for w in workflows]

    total = len(workflows)
    active = sum(1 for w in workflows if w.is_active)

    if not workflow_ids:
        return WorkflowDashboardSummaryOut(
            total_workflows=0, active_workflows=0, inactive_workflows=0, running_runs=0,
            failed_runs_24h=0, success_rate_pct=0.0, recent_runs=[], failed_workflows=[], running_workflows=[],
        )

    run_query = db.query(WorkflowRun).filter(WorkflowRun.workflow_id.in_(workflow_ids))
    recent_runs = run_query.order_by(WorkflowRun.created_at.desc()).limit(25).all()
    running = run_query.filter(WorkflowRun.status.in_(["pending", "running"])).order_by(WorkflowRun.created_at.desc()).all()
    since = datetime.utcnow() - timedelta(hours=24)
    failed_recent = (
        run_query.filter(WorkflowRun.status == "failed", WorkflowRun.created_at >= since)
        .order_by(WorkflowRun.created_at.desc()).limit(25).all()
    )

    completed_or_failed = run_query.filter(WorkflowRun.status.in_(["completed", "failed"])).all()
    if completed_or_failed:
        success_rate = round(
            100 * sum(1 for r in completed_or_failed if r.status == "completed") / len(completed_or_failed), 1,
        )
    else:
        success_rate = 0.0

    return WorkflowDashboardSummaryOut(
        total_workflows=total, active_workflows=active, inactive_workflows=total - active,
        running_runs=len(running), failed_runs_24h=len(failed_recent), success_rate_pct=success_rate,
        recent_runs=[_run_out(r) for r in recent_runs],
        failed_workflows=[_run_out(r) for r in failed_recent],
        running_workflows=[_run_out(r) for r in running],
    )


@router.get("/notifications/feed", response_model=list[WorkflowNotificationOut])
def workflow_notifications(
    repository_id: str | None = None, limit: int = Query(default=50, le=200),
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Workflow lifecycle notifications (started/completed/failed/
    requires_attention/notification-step), read from the existing AuditLog
    trail — no separate notifications table, no fake email/SMS delivery."""
    query = db.query(AuditLog).filter(
        AuditLog.organization_id == user.organization_id, AuditLog.action.like("workflow.%"),
    )
    if repository_id:
        # AuditLog.entity_id is the WorkflowRun id for lifecycle events and
        # the repository id for notification-step events; join through
        # WorkflowRun to filter lifecycle events by repository.
        run_ids = [r.id for r in db.query(WorkflowRun.id).filter(WorkflowRun.repository_id == repository_id).all()]
        query = query.filter(or_(AuditLog.entity_id == repository_id, AuditLog.entity_id.in_(run_ids or [""])))
    rows = query.order_by(AuditLog.created_at.desc()).limit(limit).all()
    return [
        WorkflowNotificationOut(id=r.id, action=r.action, entity_id=r.entity_id, details=r.details or {}, created_at=r.created_at)
        for r in rows
    ]


@router.post("/scheduler/run-due")
async def run_due_schedules(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Manually invokes the same due-schedule/metric-trigger check the
    background scheduler_loop runs periodically — useful for admins/tests
    that don't want to wait for the next tick.

    check_due_schedules/check_metric_triggers necessarily process every
    organization's due workflows in one pass (same as the real background
    loop), but the response to this caller must only reveal their own
    organization's run IDs — otherwise any authenticated user could use
    this endpoint to enumerate other tenants' scheduled-workflow activity.
    """
    started_scheduled = workflow_engine.check_due_schedules(db)
    started_metric = workflow_engine.check_metric_triggers(db)
    own_org_workflow_ids = {
        w.id for w in db.query(Workflow.id).filter(Workflow.organization_id == user.organization_id).all()
    }
    return {
        "scheduled_runs_started": [r.id for r in started_scheduled if r.workflow_id in own_org_workflow_ids],
        "metric_triggered_runs_started": [r.id for r in started_metric if r.workflow_id in own_org_workflow_ids],
    }
