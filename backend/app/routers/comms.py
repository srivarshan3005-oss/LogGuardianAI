from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.ai import orchestrator
from app.database import get_db
from app.models import AnalysisResult, Incident
from app.schemas import CommsRequest
from app.security import get_current_user_obj
from app.services import comms_templates, heuristics

router = APIRouter(prefix="/api/incidents", tags=["comms"])

VALID_CHANNELS = {"email", "slack", "teams", "discord", "github", "jira"}


@router.post("/{incident_id}/comms", response_model=dict)
async def generate_comms(incident_id: str, payload: CommsRequest, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    if payload.channel not in VALID_CHANNELS:
        raise HTTPException(status_code=400, detail=f"channel must be one of {sorted(VALID_CHANNELS)}")

    incident = db.query(Incident).filter(
        Incident.id == incident_id, Incident.organization_id == user.organization_id,
    ).first()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")

    cached = (
        db.query(AnalysisResult)
        .filter(AnalysisResult.incident_id == incident_id)
        .order_by(AnalysisResult.created_at.desc())
        .first()
    )
    analysis = heuristics.analyze_incident(incident, []) if not cached else {
        "root_cause": cached.root_cause, "fix": cached.fix, "eta": cached.eta,
        "recovery_steps": cached.recovery_steps or [],
    }

    template = comms_templates.build_message(payload.channel, incident, analysis)

    if payload.enhance:
        enhanced, provider = await orchestrator.enhance_comms(
            db, template, payload.channel,
            organization_id=user.organization_id, actor_user_id=user.id,
        )
        if enhanced:
            return {"message": enhanced, "source": "ai", "provider": provider}

    return {"message": template, "source": "template", "provider": "none"}
