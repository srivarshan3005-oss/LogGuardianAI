from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.ai import orchestrator
from app.database import get_db
from app.models import AIResponseRecord, AnalysisResult, EvidenceLink, Incident, KnowledgeBaseEntry
from app.schemas import AnalysisOut, RunbookOut, SimilarIncidentOut
from app.security import get_current_user_obj
from app.services import heuristics
from app.services.similarity import find_similar

router = APIRouter(prefix="/api/incidents", tags=["analysis"])


def _analysis_to_out(a: AnalysisResult) -> AnalysisOut:
    return AnalysisOut(
        root_cause=a.root_cause,
        severity=a.severity,
        business_impact=a.business_impact,
        affected_services=a.affected_services or [],
        fix=a.fix,
        code_suggestion=a.code_suggestion or "",
        prevention=a.prevention,
        recovery_steps=a.recovery_steps or [],
        eta=a.eta,
        confidence=a.confidence,
        source=a.source,
        what_happened=a.what_happened or "",
        why_it_happened=a.why_it_happened or "",
        technical_impact=a.technical_impact or "",
        alternative_fixes=a.alternative_fixes or [],
        evidence=a.evidence or [],
        reasoning_summary=a.reasoning_summary or "",
        assumptions=a.assumptions or [],
        limitations=a.limitations or [],
        related_incidents=a.related_incidents or [],
        related_documentation=a.related_documentation or [],
        difficulty_level=a.difficulty_level or "moderate",
        estimated_fix_time=a.estimated_fix_time or a.eta or "",
        provider=a.provider or a.source,
    )


@router.get("/{incident_id}/analysis", response_model=AnalysisOut)
async def analyze(incident_id: str, refresh: bool = False, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    incident = db.query(Incident).filter(
        Incident.id == incident_id, Incident.organization_id == user.organization_id,
    ).first()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")

    if not refresh:
        cached = (
            db.query(AnalysisResult)
            .filter(AnalysisResult.incident_id == incident_id)
            .order_by(AnalysisResult.created_at.desc())
            .first()
        )
        if cached:
            return _analysis_to_out(cached)

    related_services = [e.service for e in incident.entries[:5]]

    contract = await orchestrator.analyze_incident(
        db, incident, related_services,
        organization_id=user.organization_id, actor_user_id=user.id,
    )

    # Persist the full AIResponseContract as its own durable record (Phase 1
    # requirement: every AI response is stored independent of the feature
    # that triggered it), plus the incident-analysis-shaped cache row that
    # existing readers of AnalysisResult already rely on.
    ai_record = AIResponseRecord(
        organization_id=user.organization_id,
        user_id=user.id,
        task="analyze_incident",
        entity_type="incident",
        entity_id=incident.id,
        provider=contract.provider,
        confidence_score=contract.confidence_score,
        response_json=contract.model_dump(mode="json"),
    )
    db.add(ai_record)
    db.flush()
    for ev in contract.evidence:
        db.add(EvidenceLink(ai_response_id=ai_record.id, kind=ev.kind, reference=ev.reference, excerpt=ev.excerpt))

    # `recovery_steps` predates the Phase 1 AIResponseContract (which doesn't
    # carry this field) and is what the runbook endpoint's heuristic fallback
    # depends on — recompute it deterministically here so it's always
    # populated, regardless of which provider answered the root-cause
    # question. This is intentionally decoupled from `contract`: recovery
    # steps are a separate, deterministic concern from root-cause reasoning.
    recovery_steps = heuristics.analyze_incident(incident, related_services).get("recovery_steps", [])

    record = AnalysisResult(
        organization_id=user.organization_id,
        incident_id=incident.id,
        root_cause=contract.root_cause,
        severity=incident.severity,
        business_impact=contract.business_impact,
        affected_services=list(dict.fromkeys([incident.service, *related_services])),
        fix=contract.recommended_fix,
        code_suggestion=contract.code_suggestion,
        prevention=contract.prevention_strategy,
        recovery_steps=recovery_steps,
        eta=contract.estimated_fix_time,
        confidence=contract.confidence_score,
        source=contract.source,
        what_happened=contract.what_happened,
        why_it_happened=contract.why_it_happened,
        technical_impact=contract.technical_impact,
        alternative_fixes=contract.alternative_fixes,
        evidence=[ev.model_dump() for ev in contract.evidence],
        reasoning_summary=contract.reasoning_summary,
        assumptions=contract.assumptions,
        limitations=contract.limitations,
        related_incidents=contract.related_incidents,
        related_documentation=contract.related_documentation,
        difficulty_level=contract.difficulty_level,
        estimated_fix_time=contract.estimated_fix_time,
        provider=contract.provider,
        ai_response_id=ai_record.id,
    )
    db.add(record)
    db.commit()

    # Feed this resolution into the knowledge base for future similarity matching.
    if not db.query(KnowledgeBaseEntry).filter(KnowledgeBaseEntry.title == incident.title, KnowledgeBaseEntry.service == incident.service).first():
        db.add(KnowledgeBaseEntry(
            organization_id=user.organization_id,
            title=incident.title, service=incident.service, severity=incident.severity,
            root_cause=contract.root_cause, fix=contract.recommended_fix,
            recovery_steps=[], eta=contract.estimated_fix_time,
            confidence=contract.confidence_score, tags=[incident.service, incident.title.lower()],
        ))
        db.commit()

    return _analysis_to_out(record)


@router.post("/{incident_id}/runbook", response_model=RunbookOut)
async def runbook(incident_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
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
    analysis_dict = _analysis_to_out(cached).model_dump() if cached else heuristics.analyze_incident(incident, [])

    steps, source, provider = await orchestrator.generate_runbook(
        db, incident, analysis_dict, organization_id=user.organization_id, actor_user_id=user.id,
    )
    if not steps:
        steps = heuristics.generate_runbook_fallback(analysis_dict)
        source, provider = "heuristic", "heuristic"
    return RunbookOut(steps=steps, source=source, provider=provider)


@router.get("/{incident_id}/similar", response_model=list[SimilarIncidentOut])
def similar(incident_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    incident = db.query(Incident).filter(
        Incident.id == incident_id, Incident.organization_id == user.organization_id,
    ).first()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")

    kb_entries = db.query(KnowledgeBaseEntry).filter(
        KnowledgeBaseEntry.organization_id == user.organization_id,
    ).all()
    matches = find_similar(incident, kb_entries)
    out = []
    for m in matches:
        kb = m["entry"]
        out.append(SimilarIncidentOut(
            id=kb.id, title=kb.title, service=kb.service, severity=kb.severity,
            root_cause=kb.root_cause, fix=kb.fix,
            recovery_steps=kb.recovery_steps or [], eta=kb.eta,
            confidence=kb.confidence, tags=kb.tags or [],
            resolved_at=kb.resolved_at, score=m["score"],
        ))
    return out
