"""
Persists a structured record of every AI request into `ai_responses` (+
`evidence_links` when evidence is present). Used by every orchestrator
function so "every AI response is stored, independent of which feature
triggered it" (Phase 1 requirement) is actually true — not true only for
incident analysis, which is the one task with a dedicated cache table
(`analysis_results`) and therefore persists its own record directly in
`routers/analysis.py` (so it can link `AnalysisResult.ai_response_id`).
Runbook, chat, and comms have no dedicated cache table, so they persist
here, in the orchestrator, via this helper.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AIResponseRecord, EvidenceLink


def save_ai_response(
    db: Session,
    *,
    organization_id: str | None,
    user_id: str | None,
    task: str,
    provider: str,
    confidence_score: int | None,
    response_json: dict,
    entity_type: str | None = None,
    entity_id: str | None = None,
    evidence: list[dict] | None = None,
) -> AIResponseRecord:
    record = AIResponseRecord(
        organization_id=organization_id,
        user_id=user_id,
        task=task,
        entity_type=entity_type,
        entity_id=entity_id,
        provider=provider,
        confidence_score=confidence_score or 0,
        response_json=response_json,
    )
    db.add(record)
    db.flush()
    for ev in (evidence or []):
        db.add(EvidenceLink(
            ai_response_id=record.id,
            kind=ev.get("kind", "other"),
            reference=ev.get("reference", ""),
            excerpt=ev.get("excerpt", ""),
        ))
    db.commit()
    db.refresh(record)
    return record
