from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Incident
from app.schemas import IncidentOut
from app.security import get_current_user_obj, require_admin_obj
from app.services import security_audit
from app.services.incident_builder import rebuild_incidents

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


@router.get("/", response_model=list[IncidentOut])
def list_incidents(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return (
        db.query(Incident)
        .filter(Incident.organization_id == user.organization_id)
        .order_by(Incident.score.desc())
        .all()
    )


@router.post("/rebuild", response_model=list[IncidentOut])
def rebuild(db: Session = Depends(get_db), user=Depends(require_admin_obj)):
    """Force-recompute incident clustering from current log entries.

    Admin-only. Rebuild itself is necessarily a global operation (log
    entries across every organization are clustered together to guarantee
    incidents never drift out of sync with the underlying log rows — see
    incident_builder.rebuild_incidents), but the response returned to this
    admin must only contain their own organization's incidents, or a
    rebuild silently hands every tenant's incident data to whichever org's
    admin happened to trigger it.
    """
    all_incidents = rebuild_incidents(db)
    own_org_incidents = [i for i in all_incidents if i.organization_id == user.organization_id]
    security_audit.record_admin_action(
        db, user=user, action="admin.incidents_rebuilt", entity_type="incident",
        details={"incident_count": len(own_org_incidents)},
    )
    return own_org_incidents


@router.get("/{incident_id}", response_model=IncidentOut)
def get_incident(incident_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    incident = db.query(Incident).filter(
        Incident.id == incident_id, Incident.organization_id == user.organization_id,
    ).first()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident
