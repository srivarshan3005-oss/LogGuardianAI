"""
Clusters severe log entries (FATAL/CRITICAL/ERROR) into incidents, one per
(service, dominant error signature), and computes a composite triage score
from severity + frequency + recency — mirrors the logic used on the frontend.
"""
from collections import defaultdict
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import LogEntry, Incident

SEVERITY_RANK = {"FATAL": 3, "CRITICAL": 2, "ERROR": 1}
SEVERITY_WEIGHT = {"FATAL": 42, "CRITICAL": 30, "ERROR": 16}


def _signature(message: str) -> str:
    return message.split(":")[0].strip()


def rebuild_incidents(db: Session) -> list[Incident]:
    """Recomputes all incidents from the current set of log entries.

    This is intentionally idempotent and cheap enough to call after every
    upload: it clears old incident groupings (but keeps the log rows) and
    regenerates them fresh, so incident state never drifts from log state.
    """
    severe_entries = (
        db.query(LogEntry)
        .filter(LogEntry.level.in_(["FATAL", "CRITICAL", "ERROR"]))
        .all()
    )

    # Reset old assignments and clear previous incident rows.
    db.query(LogEntry).update({LogEntry.incident_id: None})
    db.query(Incident).delete()

    # Group by (organization_id, service) — not service alone — so incident
    # clustering never merges data across organizations, and every created
    # Incident row carries a real organization_id (Phase 1 multi-tenant
    # readiness requirement).
    by_org_service: dict[tuple, list[LogEntry]] = defaultdict(list)
    for entry in severe_entries:
        by_org_service[(entry.organization_id, entry.service)].append(entry)

    now = datetime.utcnow()
    incidents = []

    for (organization_id, service), entries in by_org_service.items():
        worst = max(entries, key=lambda e: SEVERITY_RANK.get(e.level, 0))
        first_seen = min(e.timestamp for e in entries)
        last_seen = max(e.timestamp for e in entries)

        severity_weight = SEVERITY_WEIGHT.get(worst.level, 10)
        frequency_score = min(38, len(entries) * 1.2)
        recency_hours = max(0, (now - last_seen).total_seconds() / 3600)
        recency_bonus = max(0, 20 - min(20, recency_hours / 6))
        score = round(min(100, severity_weight + frequency_score + recency_bonus), 1)

        incident = Incident(
            organization_id=organization_id,
            title=_signature(worst.message),
            service=service,
            module=worst.module,
            severity=worst.level,
            count=len(entries),
            score=score,
            first_seen=first_seen,
            last_seen=last_seen,
            sample_raw=worst.raw,
            status="open",
        )
        db.add(incident)
        db.flush()  # assigns incident.id

        for e in entries:
            e.incident_id = incident.id

        incidents.append(incident)

    db.commit()
    incidents.sort(key=lambda i: i.score, reverse=True)
    return incidents
