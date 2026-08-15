import csv
import io

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Incident
from app.security import get_current_user_obj
from app.services import heuristics

router = APIRouter(prefix="/api/reports", tags=["reports"])


def _build_report_markdown(incidents: list[Incident], kind: str) -> str:
    title = {"executive": "Executive Summary", "technical": "Technical Incident Report"}.get(kind, "Incident Summary Report")
    lines = [f"# LogGuardian AI — {title}", ""]
    lines.append("## Incidents")
    for inc in incidents:
        lines.append(f"### {inc.id} — {inc.title}")
        lines.append(f"- Service: {inc.service}")
        lines.append(f"- Severity: {inc.severity}")
        lines.append(f"- Occurrences: {inc.count}")
        lines.append(f"- Score: {inc.score}")
        if kind != "executive":
            lines.append(f"- Sample log: `{inc.sample_raw}`")
        lines.append("")

    if kind != "incident":
        lines.append("## Timeline")
        for inc in sorted(incidents, key=lambda i: i.first_seen):
            lines.append(f"- {inc.first_seen} → {inc.last_seen}: **{inc.id}** ({inc.service}, {inc.severity})")
        lines.append("")

        lines.append("## Recommendations")
        for inc in incidents[:5]:
            analysis = heuristics.analyze_incident(inc, [])
            lines.append(f"- **{inc.id} ({inc.service})**: {analysis['prevention']}")
        lines.append("")

    return "\n".join(lines)


@router.get("/markdown", response_class=PlainTextResponse)
def report_markdown(kind: str = "incident", db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    incidents = (
        db.query(Incident)
        .filter(Incident.organization_id == user.organization_id)
        .order_by(Incident.score.desc())
        .all()
    )
    return _build_report_markdown(incidents, kind)


@router.get("/html", response_class=PlainTextResponse)
def report_html(kind: str = "incident", db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    incidents = (
        db.query(Incident)
        .filter(Incident.organization_id == user.organization_id)
        .order_by(Incident.score.desc())
        .all()
    )
    md = _build_report_markdown(incidents, kind)
    escaped = md.replace("<", "&lt;").replace(">", "&gt;")
    return f'<html><body><pre style="font-family:monospace;white-space:pre-wrap;">{escaped}</pre></body></html>'


@router.get("/csv")
def report_csv(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    incidents = (
        db.query(Incident)
        .filter(Incident.organization_id == user.organization_id)
        .order_by(Incident.score.desc())
        .all()
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "title", "service", "severity", "occurrences", "score", "first_seen", "last_seen"])
    for inc in incidents:
        writer.writerow([inc.id, inc.title, inc.service, inc.severity, inc.count, inc.score, inc.first_seen, inc.last_seen])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=logguardian-incidents.csv"},
    )
