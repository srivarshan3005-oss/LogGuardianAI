"""Unified, ownership-scoped view over durable agent and workflow executions.
The underlying domain records remain authoritative; this API does not create
shadow task state or duplicate execution records.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AgentRun, Workflow, WorkflowRun
from app.security import get_current_user_obj

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _workflow_task(run: WorkflowRun, workflow: Workflow) -> dict:
    return {
        "id": run.id, "kind": "workflow", "title": workflow.name,
        "status": run.status, "created_at": run.created_at,
        "started_at": run.started_at, "completed_at": run.completed_at,
        "error": run.error, "cancel_requested": run.cancel_requested,
        "workflow_id": workflow.id, "repository_id": run.repository_id,
    }


def _agent_task(run: AgentRun) -> dict:
    total = len(run.tasks or [])
    completed = sum(1 for item in (run.tasks or []) if item.status == "completed")
    status = run.status
    return {
        "id": run.id, "kind": "agent", "title": (run.request_text or "Agent task")[:120],
        "status": status, "created_at": run.created_at,
        "started_at": run.created_at if status == "running" else None,
        "completed_at": run.completed_at, "error": None,
        "progress": {"completed": completed, "total": total},
        "repository_id": run.repository_id,
    }


@router.get("")
def list_tasks(
    status: str | None = None, limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """List only tasks initiated by the authenticated user in their org."""
    allowed = {"pending", "running", "completed", "failed", "cancelled"}
    if status and status not in allowed:
        raise HTTPException(status_code=422, detail="Unsupported task status.")

    workflow_query = db.query(WorkflowRun).filter(
        WorkflowRun.organization_id == user.organization_id,
        WorkflowRun.triggered_by_user_id == user.id,
    )
    if status:
        workflow_query = workflow_query.filter(WorkflowRun.status == status)
    workflow_rows = workflow_query.order_by(WorkflowRun.created_at.desc()).limit(limit).all()
    workflow_ids = {row.workflow_id for row in workflow_rows}
    workflows = {row.id: row for row in db.query(Workflow).filter(
        Workflow.id.in_(workflow_ids), Workflow.organization_id == user.organization_id,
    ).all()} if workflow_ids else {}
    items = [_workflow_task(row, workflows[row.workflow_id]) for row in workflow_rows if row.workflow_id in workflows]

    agent_query = db.query(AgentRun).filter(
        AgentRun.organization_id == user.organization_id, AgentRun.user_id == user.id,
    )
    if status:
        agent_query = agent_query.filter(AgentRun.status == status)
    agent_rows = agent_query.order_by(AgentRun.created_at.desc()).limit(limit).all()
    items.extend(_agent_task(row) for row in agent_rows)
    items.sort(key=lambda item: item["created_at"] or 0, reverse=True)
    return {"items": items[:limit], "limit": limit}


@router.get("/{task_id}")
def get_task(task_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    workflow_run = db.query(WorkflowRun).filter(
        WorkflowRun.id == task_id, WorkflowRun.organization_id == user.organization_id,
        WorkflowRun.triggered_by_user_id == user.id,
    ).first()
    if workflow_run:
        workflow = db.query(Workflow).filter(
            Workflow.id == workflow_run.workflow_id, Workflow.organization_id == user.organization_id,
        ).first()
        if not workflow:
            raise HTTPException(status_code=404, detail="Task not found")
        result = _workflow_task(workflow_run, workflow)
        result["steps"] = [{
            "id": step.id, "step_id": step.step_id, "type": step.step_type,
            "name": step.name, "status": step.status, "attempts": step.attempts,
            "error": step.error, "output": step.output or {},
        } for step in workflow_run.steps]
        return result

    agent_run = db.query(AgentRun).filter(
        AgentRun.id == task_id, AgentRun.organization_id == user.organization_id,
        AgentRun.user_id == user.id,
    ).first()
    if agent_run:
        result = _agent_task(agent_run)
        result["agents"] = [{
            "name": item.agent_name, "status": item.status,
            "reasoning_summary": item.reasoning_summary, "error": item.error,
            "output": item.output or {},
        } for item in agent_run.tasks]
        return result
    raise HTTPException(status_code=404, detail="Task not found")


@router.post("/{task_id}/cancel")
def cancel_task(task_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    run = db.query(WorkflowRun).filter(
        WorkflowRun.id == task_id, WorkflowRun.organization_id == user.organization_id,
        WorkflowRun.triggered_by_user_id == user.id,
    ).first()
    if not run:
        raise HTTPException(status_code=404, detail="Cancellable task not found")
    if run.status in {"completed", "failed", "cancelled"}:
        raise HTTPException(status_code=409, detail=f"Task is already {run.status}.")
    run.cancel_requested = True
    db.add(run)
    db.commit()
    return {"id": run.id, "status": run.status, "cancel_requested": True}
