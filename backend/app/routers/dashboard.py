from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import LogEntry, Incident
from app.schemas import DashboardStats
from app.security import get_current_user_obj
from app.services.infrastructure import aggregator as infra_aggregator, connections as infra_conn_service

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

SEVERE = ("FATAL", "CRITICAL", "ERROR")
DAY = timedelta(days=1)


@router.get("/stats", response_model=DashboardStats)
def stats(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    logs = db.query(LogEntry).filter(LogEntry.organization_id == user.organization_id).all()
    incidents = db.query(Incident).filter(Incident.organization_id == user.organization_id).all()

    critical = sum(1 for l in logs if l.level in ("FATAL", "CRITICAL"))
    warnings = sum(1 for l in logs if l.level == "WARNING")
    errors = sum(1 for l in logs if l.level == "ERROR")
    fatal = sum(1 for l in logs if l.level == "FATAL")
    resolved = int(len(incidents) * 0.62)

    crash_probability = min(96, max(3, round((fatal * 6 + critical * 1.5) / max(len(logs), 1) * 100)))
    health = max(100 - critical * 3 - errors, 42)

    return DashboardStats(
        total_logs=len(logs),
        critical=critical,
        warnings=warnings,
        errors=errors,
        incidents=len(incidents),
        resolved=resolved,
        pending=max(len(incidents) - resolved, 0),
        ai_confidence=91,
        system_health=health,
        crash_probability=crash_probability,
    )


@router.get("/trend/hourly", response_model=list[dict])
def hourly_trend(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Error/warning counts by hour, scoped strictly to the last 24h."""
    now = datetime.utcnow()
    recent = db.query(LogEntry).filter(
        LogEntry.timestamp >= now - DAY, LogEntry.organization_id == user.organization_id,
    ).all()
    buckets = defaultdict(lambda: {"errors": 0, "warnings": 0})
    for l in recent:
        key = f"{l.timestamp.hour:02d}:00"
        if l.level in SEVERE:
            buckets[key]["errors"] += 1
        elif l.level == "WARNING":
            buckets[key]["warnings"] += 1
    return [{"hour": k, **v} for k, v in sorted(buckets.items())]


@router.get("/trend/weekly", response_model=list[dict])
def weekly_trend(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    now = datetime.utcnow()
    logs = db.query(LogEntry).filter(LogEntry.organization_id == user.organization_id).all()
    weeks = [{"label": f"W-{7-i}", "errors": 0, "warnings": 0} for i in range(8)]
    for l in logs:
        age_days = (now - l.timestamp).total_seconds() / DAY.total_seconds()
        week_idx = 7 - min(7, int(age_days // 7))
        if 0 <= week_idx <= 7:
            if l.level in SEVERE:
                weeks[week_idx]["errors"] += 1
            elif l.level == "WARNING":
                weeks[week_idx]["warnings"] += 1
    return weeks


@router.get("/trend/monthly", response_model=list[dict])
def monthly_trend(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    now = datetime.utcnow()
    logs = db.query(LogEntry).filter(LogEntry.organization_id == user.organization_id).all()
    months = []
    for i in range(6):
        month_index = (now.month - (5 - i) - 1) % 12 + 1
        year_offset = (now.month - (5 - i) - 1) // 12
        months.append({"key": f"{now.year + year_offset}-{month_index}", "label": datetime(2000, month_index, 1).strftime("%b"), "errors": 0})
    for l in logs:
        key = f"{l.timestamp.year}-{l.timestamp.month}"
        bucket = next((m for m in months if m["key"] == key), None)
        if bucket and l.level in SEVERE:
            bucket["errors"] += 1
    return [{"label": m["label"], "errors": m["errors"]} for m in months]


@router.get("/analytics/top-root-causes", response_model=list[dict])
def top_root_causes(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    logs = db.query(LogEntry).filter(
        LogEntry.level.in_(SEVERE), LogEntry.organization_id == user.organization_id,
    ).all()
    counts = defaultdict(int)
    for l in logs:
        signature = l.message.split(":")[0].strip()
        counts[signature] += 1
    top = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:5]
    return [{"cause": c, "count": n} for c, n in top]


@router.get("/analytics/most-failing-services", response_model=list[dict])
def most_failing_services(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    logs = db.query(LogEntry).filter(
        LogEntry.level.in_(SEVERE), LogEntry.organization_id == user.organization_id,
    ).all()
    counts = defaultdict(int)
    for l in logs:
        counts[l.service] += 1
    top = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:5]
    return [{"service": s, "errors": n} for s, n in top]


@router.get("/analytics/incident-growth", response_model=list[dict])
def incident_growth(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Severe log entries per day over the last 14 days — a proxy for incident volume."""
    now = datetime.utcnow()
    logs = db.query(LogEntry).filter(
        LogEntry.level.in_(SEVERE), LogEntry.organization_id == user.organization_id,
    ).all()
    days = [{"label": (now - timedelta(days=13 - i)).strftime("%b %d"), "count": 0} for i in range(14)]
    for l in logs:
        age_days = (now - l.timestamp).total_seconds() / DAY.total_seconds()
        idx = 13 - min(13, int(age_days))
        if 0 <= idx <= 13:
            days[idx]["count"] += 1
    return days


@router.get("/analytics/recovery-time", response_model=list[dict])
def recovery_time(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Simulated resolution-time-in-minutes per incident, seeded deterministically off incident data."""
    incidents = (
        db.query(Incident)
        .filter(Incident.organization_id == user.organization_id)
        .order_by(Incident.score.desc())
        .limit(8)
        .all()
    )
    out = []
    for i, inc in enumerate(incidents):
        seed = (inc.count * 13 + i * 7) % 60
        bonus = 25 if inc.severity == "FATAL" else 12 if inc.severity == "CRITICAL" else 0
        out.append({"label": inc.id.replace("INC-", "#"), "minutes": 8 + seed + bonus})
    return out


@router.get("/infrastructure")
async def infrastructure_summary(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Concise, real-data Infrastructure section for the main dashboard —
    reuses the existing Infrastructure Intelligence aggregator (Phase 5)
    and connection service directly; this endpoint adds no independent
    infrastructure logic, only a smaller, dashboard-shaped projection of
    the same data the full Infrastructure page (GET /api/infrastructure/*)
    already exposes, scoped to the caller's own organization."""
    connections = infra_conn_service.list_connections(db, user.organization_id)
    overview = await infra_aggregator.infrastructure_overview(db, user.organization_id)

    healthy = sum(1 for c in connections if c.status == "connected")
    unhealthy = sum(1 for c in connections if c.status in ("unavailable", "invalid"))
    last_sync_at = max(
        (c.last_checked_at for c in connections if c.last_checked_at is not None), default=None,
    )

    if not connections:
        overall_health = "no_connections"
    elif unhealthy == 0:
        overall_health = "healthy"
    elif healthy == 0:
        overall_health = "unavailable"
    else:
        overall_health = "degraded"

    return {
        "overall_health": overall_health,
        "total_connections": len(connections),
        "connected_sources": healthy,
        "unavailable_sources": unhealthy,
        "active_incidents": overview["active_incidents"],
        "last_synchronized_at": last_sync_at.isoformat() if last_sync_at else None,
        "recent_critical_events": overview["recent_failures"][:5],
        "recent_deployments": overview["recent_deployments"][:5],
    }
