from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, UploadFile, File
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import LogEntry
from app.schemas import LogEntryOut, LogUploadRequest
from app.security import get_current_user_obj
from app.services.log_parser import parse_log_text, parse_json_log_text
from app.services.incident_builder import rebuild_incidents

router = APIRouter(prefix="/api/logs", tags=["logs"])


@router.post("/upload/text", response_model=dict)
def upload_text(
    payload: LogUploadRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    """Paste-a-blob-of-text upload path — mirrors the frontend's textarea flow."""
    parsed = parse_log_text(payload.text)
    for row in parsed:
        db.add(LogEntry(organization_id=user.organization_id, **row))
    db.commit()
    rebuild_incidents(db)
    return {"ingested": len(parsed)}


@router.post("/upload/files", response_model=dict)
async def upload_files(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    """Real multi-file upload. .log/.txt are parsed; .zip is accepted but
    acknowledged as unsupported for in-process extraction (see README) —
    extract it client-side or add a zipfile-based extraction step here."""
    ingested = 0
    skipped = []
    for f in files:
        name_lower = f.filename.lower()
        if name_lower.endswith(".zip"):
            skipped.append(f.filename)
            continue
        raw = (await f.read()).decode("utf-8", errors="ignore")
        parsed = parse_json_log_text(raw) if name_lower.endswith(".json") else parse_log_text(raw)
        for row in parsed:
            db.add(LogEntry(organization_id=user.organization_id, **row))
        ingested += len(parsed)
    db.commit()
    if ingested:
        rebuild_incidents(db)
    return {"ingested": ingested, "skipped_archives": skipped}


@router.get("/", response_model=list[LogEntryOut])
def search_logs(
    query: Optional[str] = None,
    level: Optional[str] = None,
    service: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    """Advanced Search — filters by keyword, severity, service, and date range."""
    q = db.query(LogEntry).filter(LogEntry.organization_id == user.organization_id)
    if query:
        like = f"%{query}%"
        q = q.filter(or_(LogEntry.message.ilike(like), LogEntry.service.ilike(like), LogEntry.module.ilike(like)))
    if level and level != "ALL":
        q = q.filter(LogEntry.level == level)
    if service and service != "ALL":
        q = q.filter(LogEntry.service == service)
    if date_from:
        q = q.filter(LogEntry.timestamp >= date_from)
    if date_to:
        q = q.filter(LogEntry.timestamp <= date_to)
    return q.order_by(LogEntry.timestamp.desc()).limit(min(limit, 1000)).all()
