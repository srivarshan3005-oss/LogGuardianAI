from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import KnowledgeBaseEntry
from app.schemas import KnowledgeBaseOut
from app.security import get_current_user_obj

router = APIRouter(prefix="/api/knowledge-base", tags=["knowledge-base"])


def _to_out(kb: KnowledgeBaseEntry) -> KnowledgeBaseOut:
    return KnowledgeBaseOut(
        id=kb.id, title=kb.title, service=kb.service, severity=kb.severity,
        root_cause=kb.root_cause, fix=kb.fix,
        recovery_steps=kb.recovery_steps or [],
        eta=kb.eta, confidence=kb.confidence,
        tags=kb.tags or [], resolved_at=kb.resolved_at,
    )


@router.get("/", response_model=list[KnowledgeBaseOut])
def list_kb(
    query: Optional[str] = None,
    severity: Optional[str] = None,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    q = db.query(KnowledgeBaseEntry).filter(KnowledgeBaseEntry.organization_id == user.organization_id)
    if query:
        like = f"%{query}%"
        q = q.filter(or_(
            KnowledgeBaseEntry.title.ilike(like),
            KnowledgeBaseEntry.service.ilike(like),
            KnowledgeBaseEntry.root_cause.ilike(like),
        ))
    if severity and severity != "ALL":
        q = q.filter(KnowledgeBaseEntry.severity == severity)
    return [_to_out(kb) for kb in q.order_by(KnowledgeBaseEntry.resolved_at.desc()).all()]


@router.get("/compare", response_model=list[KnowledgeBaseOut])
def compare(ids: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Pass ids as a comma-separated pair, e.g. ?ids=KB-1234,KB-5678"""
    id_list = [i.strip() for i in ids.split(",") if i.strip()][:2]
    entries = db.query(KnowledgeBaseEntry).filter(
        KnowledgeBaseEntry.id.in_(id_list), KnowledgeBaseEntry.organization_id == user.organization_id,
    ).all()
    if len(entries) != len(id_list):
        raise HTTPException(status_code=404, detail="One or more knowledge base entries not found")
    return [_to_out(kb) for kb in entries]


@router.get("/confidence-trend", response_model=list[dict])
def confidence_trend(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Powers the AI Confidence Dashboard chart."""
    entries = (
        db.query(KnowledgeBaseEntry)
        .filter(KnowledgeBaseEntry.organization_id == user.organization_id)
        .order_by(KnowledgeBaseEntry.resolved_at.asc())
        .limit(10)
        .all()
    )
    return [{"label": e.id.replace("KB-", "#"), "confidence": e.confidence} for e in entries]
