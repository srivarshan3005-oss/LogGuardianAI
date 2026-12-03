"""
Writes an AuditLog row for every AI request that passes through the
orchestrator — what was sent (summarized, not the full raw content), which
provider handled it, what was redacted, and basic outcome metadata. This is
what makes the governance layer's "audit trail for every AI request"
requirement real rather than aspirational, and is also what the Phase 4
Compliance Mapper feature will build reporting on top of later.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AuditLog


def record_ai_request(
    db: Session,
    *,
    organization_id: str | None,
    actor_user_id: str | None,
    task: str,
    provider_used: str,
    classification_tags: list[str],
    redactions_applied: list[str],
    external_ai_allowed: bool,
    confidence_score: int | None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    extra: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="ai.request",
        entity_type=entity_type,
        entity_id=entity_id,
        details={
            "task": task,
            "provider_used": provider_used,
            "classification_tags": classification_tags,
            "redactions_applied": redactions_applied,
            "external_ai_allowed": external_ai_allowed,
            "confidence_score": confidence_score,
            # Additive (Milestone 1): task-specific metadata such as model,
            # status and token counts. Never contains message content.
            **({"extra": extra} if extra else {}),
        },
    )
    db.add(entry)
    db.commit()
    return entry
