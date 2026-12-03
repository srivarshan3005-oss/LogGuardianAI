from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.ai import orchestrator
from app.database import get_db
from app.models import LogEntry, Incident
from app.schemas import ChatRequest, ChatResponse
from app.security import get_current_user_obj

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/", response_model=ChatResponse)
async def chat(payload: ChatRequest, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    recent_logs = (
        db.query(LogEntry)
        .filter(LogEntry.organization_id == user.organization_id)
        .order_by(LogEntry.timestamp.desc())
        .limit(80)
        .all()
    )
    incidents = (
        db.query(Incident)
        .filter(Incident.organization_id == user.organization_id)
        .order_by(Incident.score.desc())
        .all()
    )

    log_context = "\n".join(l.raw for l in reversed(recent_logs))
    incident_summary = "; ".join(f"{i.id} ({i.service}, {i.severity}, {i.count}x)" for i in incidents)

    reply, source, provider = await orchestrator.chat(
        db, payload.message, log_context, incident_summary, recent_logs, incidents,
        organization_id=user.organization_id, actor_user_id=user.id,
    )
    return ChatResponse(reply=reply, source=source, provider=provider)
