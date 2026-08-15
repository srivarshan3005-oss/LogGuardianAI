"""API surface for the AI Multi-Agent Framework (see
app/services/multi_agent.py). Covers stateless multi-agent requests, the
multi-turn Agent Session API ("Conversation Memory"), individual run
inspection (execution timeline for one request), and the Multi-Agent
Dashboard. Every specialist agent this router triggers reuses an existing
Repository Intelligence service — nothing here re-implements analysis.
"""
from __future__ import annotations

from datetime import datetime
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AgentRun, AgentSession, AgentSessionMessage, AgentTaskExecution
from app.routers.repositories import _get_repo_or_404
from app.schemas import (
    AgentAskRequest, AgentDashboardOut, AgentDashboardRunSummaryOut, AgentDashboardTaskStatusOut,
    AgentRunDetailOut, AgentRunOut, AgentSessionCreateRequest, AgentSessionDetailOut, AgentSessionMessageOut,
    AgentSessionMessageRequest, AgentSessionOut, AgentTaskExecutionOut,
)
from app.security import get_current_user_obj
from app.services.multi_agent import AGENT_NAMES, coordinator

router = APIRouter(prefix="/api/repositories", tags=["multi-agent"])


def _run_out(run: AgentRun) -> AgentRunOut:
    return AgentRunOut(
        id=run.id, repository_id=run.repository_id, session_id=run.session_id,
        request_text=run.request_text, plan=run.plan or [], agents_used=run.agents_used or [],
        status=run.status, answer=run.answer, confidence=run.confidence,
        created_at=run.created_at, completed_at=run.completed_at,
    )


def _session_out(session: AgentSession) -> AgentSessionOut:
    return AgentSessionOut(
        id=session.id, repository_id=session.repository_id, title=session.title or "",
        created_at=session.created_at, updated_at=session.updated_at, message_count=len(session.messages),
    )


def _get_session_or_404(repo_id: str, session_id: str, db: Session) -> AgentSession:
    session = db.query(AgentSession).filter(
        AgentSession.id == session_id, AgentSession.repository_id == repo_id,
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Agent session not found")
    return session


def _persist_run(
    db: Session, repo_id: str, message: str, coordinator_result: dict, *,
    session_id: str | None = None, organization_id: str | None = None, actor_user_id: str | None = None,
) -> AgentRun:
    """Persists one AgentCoordinator.run() result as an AgentRun plus its
    AgentTaskExecution rows — the durable record the dashboard and
    execution-timeline endpoints read from."""
    run = AgentRun(
        repository_id=repo_id, session_id=session_id, organization_id=organization_id, user_id=actor_user_id,
        request_text=message, plan=coordinator_result["plan"], agents_used=coordinator_result["agents_used"],
        status="completed" if coordinator_result["task_executions"] else "failed",
        answer=coordinator_result["answer"], confidence=coordinator_result["confidence"],
        completed_at=datetime.utcnow(),
    )
    db.add(run)
    db.flush()

    for t in coordinator_result["task_executions"]:
        db.add(AgentTaskExecution(
            run_id=run.id, agent_name=t["agent_name"], subtask=t["subtask"], sequence=t["sequence"],
            status=t["status"], reasoning_summary=t["reasoning_summary"],
            output={**t["output"], "answer": t["answer"], "confidence": t["confidence"]},
            error=t["error"], started_at=t["started_at"], completed_at=t["completed_at"],
        ))
    if any(t["status"] == "failed" for t in coordinator_result["task_executions"]) and \
            any(t["status"] == "completed" for t in coordinator_result["task_executions"]):
        run.status = "completed"  # partial success still yields a usable merged answer
    elif coordinator_result["task_executions"] and all(
        t["status"] == "failed" for t in coordinator_result["task_executions"]
    ):
        run.status = "failed"

    db.commit()
    db.refresh(run)
    return run


# --- Stateless multi-agent request (Agent Coordinator) -------------------------

@router.post("/{repo_id}/agents/ask", response_model=AgentRunOut)
async def ask_agents(
    repo_id: str, payload: AgentAskRequest,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Single-shot multi-agent request with no conversation state — the
    coordinator plans, executes, and merges agent output, then persists
    the run so it appears in the Multi-Agent Dashboard."""
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    if not payload.message.strip():
        raise HTTPException(status_code=422, detail="message must not be empty")
    if payload.force_agents:
        invalid = [a for a in payload.force_agents if a not in AGENT_NAMES]
        if invalid:
            raise HTTPException(status_code=422, detail=f"Unknown agent(s): {invalid}. Valid: {AGENT_NAMES}")

    result = await coordinator.run(
        db, repo, payload.message.strip(), path=payload.path, force_agents=payload.force_agents,
        organization_id=user.organization_id, actor_user_id=user.id,
    )
    run = _persist_run(
        db, repo_id, payload.message.strip(), result,
        organization_id=user.organization_id, actor_user_id=user.id,
    )
    return _run_out(run)


# --- Individual run inspection (execution timeline for one request) ------------

@router.get("/{repo_id}/agents/runs/{run_id}", response_model=AgentRunDetailOut)
def get_agent_run(repo_id: str, run_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    _get_repo_or_404(repo_id, db, user.organization_id)
    run = db.query(AgentRun).filter(AgentRun.id == run_id, AgentRun.repository_id == repo_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    return AgentRunDetailOut(
        **_run_out(run).model_dump(), tasks=[AgentTaskExecutionOut.model_validate(t) for t in run.tasks],
    )


# --- Agent Session API (multi-turn conversation memory) ------------------------

@router.post("/{repo_id}/agents/sessions", response_model=AgentSessionOut, status_code=201)
def create_agent_session(
    repo_id: str, payload: AgentSessionCreateRequest,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    _get_repo_or_404(repo_id, db, user.organization_id)
    session = AgentSession(
        repository_id=repo_id, organization_id=user.organization_id, user_id=user.id,
        title=(payload.title or "").strip()[:200],
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return _session_out(session)


@router.get("/{repo_id}/agents/sessions", response_model=list[AgentSessionOut])
def list_agent_sessions(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    _get_repo_or_404(repo_id, db, user.organization_id)
    sessions = (
        db.query(AgentSession)
        .filter(AgentSession.repository_id == repo_id)
        .order_by(AgentSession.updated_at.desc())
        .all()
    )
    return [_session_out(s) for s in sessions]


@router.get("/{repo_id}/agents/sessions/{session_id}", response_model=AgentSessionDetailOut)
def get_agent_session(
    repo_id: str, session_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    _get_repo_or_404(repo_id, db, user.organization_id)
    session = _get_session_or_404(repo_id, session_id, db)
    return AgentSessionDetailOut(
        **_session_out(session).model_dump(),
        messages=[AgentSessionMessageOut.model_validate(m) for m in session.messages],
    )


@router.delete("/{repo_id}/agents/sessions/{session_id}", status_code=204)
def delete_agent_session(
    repo_id: str, session_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    _get_repo_or_404(repo_id, db, user.organization_id)
    session = _get_session_or_404(repo_id, session_id, db)
    db.delete(session)  # messages + runs cascade-delete via ondelete=CASCADE
    db.commit()


@router.post("/{repo_id}/agents/sessions/{session_id}/messages", response_model=AgentSessionDetailOut)
async def post_agent_session_message(
    repo_id: str, session_id: str, payload: AgentSessionMessageRequest,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Posts a user message into a session and returns the full session
    (including the coordinator's merged reply). Prior turns replay into
    the Repository Agent's prompt as context memory, same bounded-history
    discipline as the Assistant Conversation API."""
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    session = _get_session_or_404(repo_id, session_id, db)
    if not payload.message.strip():
        raise HTTPException(status_code=422, detail="message must not be empty")
    if payload.force_agents:
        invalid = [a for a in payload.force_agents if a not in AGENT_NAMES]
        if invalid:
            raise HTTPException(status_code=422, detail=f"Unknown agent(s): {invalid}. Valid: {AGENT_NAMES}")

    history = [
        {"role": m.role, "content": m.content} for m in session.messages if m.role in ("user", "coordinator")
    ]

    user_msg = AgentSessionMessage(session_id=session.id, role="user", content=payload.message.strip())
    db.add(user_msg)
    db.flush()

    result = await coordinator.run(
        db, repo, payload.message.strip(), path=payload.path, history=history, force_agents=payload.force_agents,
        organization_id=user.organization_id, actor_user_id=user.id,
    )
    run = _persist_run(
        db, repo_id, payload.message.strip(), result, session_id=session.id,
        organization_id=user.organization_id, actor_user_id=user.id,
    )

    coordinator_msg = AgentSessionMessage(
        session_id=session.id, run_id=run.id, role="coordinator", content=result["answer"],
    )
    db.add(coordinator_msg)

    if not session.title:
        session.title = payload.message.strip()[:80]
    session.updated_at = datetime.utcnow()
    db.add(session)
    db.commit()
    db.refresh(session)

    return AgentSessionDetailOut(
        **_session_out(session).model_dump(),
        messages=[AgentSessionMessageOut.model_validate(m) for m in session.messages],
    )


# --- Multi-Agent Dashboard -------------------------------------------------------

@router.get("/{repo_id}/agents/dashboard", response_model=AgentDashboardOut)
def agent_dashboard(repo_id: str, limit: int = 25, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Active agents, task status per agent, execution timeline, and
    recent-run history — everything the Multi-Agent Dashboard spec asks
    for, all read from persisted AgentRun/AgentTaskExecution rows."""
    _get_repo_or_404(repo_id, db, user.organization_id)

    runs = (
        db.query(AgentRun)
        .filter(AgentRun.repository_id == repo_id)
        .order_by(AgentRun.created_at.desc())
        .limit(limit)
        .all()
    )
    total_runs = db.query(AgentRun).filter(AgentRun.repository_id == repo_id).count()

    tasks = (
        db.query(AgentTaskExecution)
        .join(AgentRun, AgentTaskExecution.run_id == AgentRun.id)
        .filter(AgentRun.repository_id == repo_id)
        .all()
    )
    by_agent: dict[str, dict] = defaultdict(lambda: {"completed": 0, "failed": 0, "confidences": []})
    for t in tasks:
        bucket = by_agent[t.agent_name]
        if t.status == "completed":
            bucket["completed"] += 1
            conf = (t.output or {}).get("confidence")
            if isinstance(conf, (int, float)):
                bucket["confidences"].append(conf)
        elif t.status == "failed":
            bucket["failed"] += 1

    task_status = [
        AgentDashboardTaskStatusOut(
            agent_name=name, completed=b["completed"], failed=b["failed"],
            average_confidence=round(sum(b["confidences"]) / len(b["confidences"]), 1) if b["confidences"] else 0.0,
        )
        for name, b in sorted(by_agent.items())
    ]

    summaries = [
        AgentDashboardRunSummaryOut(
            id=r.id, request_text=r.request_text, status=r.status, agents_used=r.agents_used or [],
            confidence=r.confidence, created_at=r.created_at, completed_at=r.completed_at,
        )
        for r in runs
    ]

    return AgentDashboardOut(
        repository_id=repo_id,
        active_agents=AGENT_NAMES,
        total_runs=total_runs,
        task_status=task_status,
        execution_timeline=summaries,
        recent_runs=summaries,
    )
