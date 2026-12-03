"""Authenticated, stateless data-analysis API (CSV / XLSX). Nothing is stored."""
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import AuditLog
from app.rate_limit import limiter
from app.security import get_current_user_obj
from app.services import data_analysis as svc
from app.services import data_interpretation as interp

router = APIRouter(prefix="/api/v1/data-analysis", tags=["data analysis"])


async def _run(file: UploadFile) -> dict:
    data = await file.read(svc.MAX_BYTES + 1)
    try:
        return svc.analyze_bytes(file.filename or "", data)
    except svc.DataAnalysisError as e:
        raise HTTPException(e.status, str(e)) from None


@router.post("/analyze")
@limiter.limit(settings.rate_limit_upload)
async def analyze(request: Request, file: UploadFile = File(...), user=Depends(get_current_user_obj)):
    return await _run(file)


@router.post("/export-profile")
@limiter.limit(settings.rate_limit_upload)
async def export_profile(request: Request, file: UploadFile = File(...), user=Depends(get_current_user_obj)):
    result = await _run(file)
    return Response(svc.profile_to_csv(result), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="column-profile.csv"',
                             "X-Content-Type-Options": "nosniff"})


@router.post("/interpret")
@limiter.limit(settings.rate_limit_chat)
async def interpret(request: Request, file: UploadFile = File(...), question: str = Form("", max_length=interp.MAX_QUESTION_CHARS),
                    provider: str | None = Form(None, max_length=40), model: str | None = Form(None, max_length=120),
                    include_value_samples: bool = Form(False), db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Deterministic analysis (always) + an optional AI explanation of it.

    The analysis is computed exactly as in /analyze. The explanation is produced by a model that only sees an
    aggregate summary, goes through the organisation's AI policy, and has every figure checked against the
    computed results. If no model is available the analysis is still returned with interpretation.available=false."""
    analysis = await _run(file)
    result = await interp.interpret(db, user, analysis, question=question, provider=provider or None, model=model or None,
                                    include_value_samples=include_value_samples)
    db.add(AuditLog(organization_id=user.organization_id, actor_user_id=user.id, action="data_analysis.interpret",
                    entity_type="data_analysis", entity_id=None,
                    details={"rows": analysis["rows"], "columns": analysis["columns_count"], "available": result["available"],
                             "provider": result.get("provider"), "external": result.get("external", False),
                             "value_samples_sent": bool(include_value_samples),
                             "unverified_figures": len((result.get("grounding") or {}).get("unverified_figures", []))}))
    db.commit()
    return {"analysis": analysis, "interpretation": result}
