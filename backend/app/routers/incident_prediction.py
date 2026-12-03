"""API surface for the AI Incident Prediction Engine (see
app/services/incident_prediction.py). All endpoints are repo-scoped and
computed at request time from data Repository Intelligence already indexes
— no new tables, same pattern as app/routers/repositories.py's /health
endpoint."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.routers.repositories import _get_repo_or_404
from app.schemas import (
    DependencyRiskOut,
    FileRiskOut,
    HotspotPredictionSectionOut,
    ModuleRiskOut,
    PredictedIncidentOut,
    PredictionDashboardOut,
    PredictionRecommendationOut,
    PredictionTrendsOut,
    RepositoryRiskOut,
    SecurityFindingOut,
)
from app.security import get_current_user_obj
from app.services import incident_prediction

router = APIRouter(prefix="/api/repositories", tags=["incident-prediction"])


@router.get("/{repo_id}/predictions/dashboard", response_model=PredictionDashboardOut)
def prediction_dashboard(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Full AI Incident Prediction Engine payload: repository/module/file risk
    scores, predicted incidents, hotspot trends, dependency risk, commit/bug-fix
    activity trend, security findings, and recommendations."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return incident_prediction.build_prediction_dashboard(db, repo_id)


@router.get("/{repo_id}/predictions/risk", response_model=RepositoryRiskOut)
def repository_risk(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Repository-wide risk score and severity classification."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return incident_prediction.repository_risk_score(db, repo_id)


@router.get("/{repo_id}/predictions/files/risk", response_model=list[FileRiskOut])
def file_risk(
    repo_id: str,
    min_severity: str | None = Query(None, description="Filter to this severity or higher: low|medium|high|critical"),
    limit: int = Query(default=50, le=500),
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Per-file failure-probability scores, optionally filtered by minimum severity."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    scores = incident_prediction.file_risk_scores(db, repo_id)
    if min_severity:
        order = ["low", "medium", "high", "critical"]
        try:
            floor = order.index(min_severity.lower())
        except ValueError:
            floor = 0
        scores = [s for s in scores if order.index(s["severity"]) >= floor]
    return scores[:limit]


@router.get("/{repo_id}/predictions/modules/risk", response_model=list[ModuleRiskOut])
def module_risk(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Risk aggregated by module (directory prefix) — highlights which parts
    of the repository, not just which files, are trending unstable."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return incident_prediction.module_risk_scores(db, repo_id)


@router.get("/{repo_id}/predictions/incidents", response_model=list[PredictedIncidentOut])
def predicted_incidents(repo_id: str, limit: int = Query(default=15, le=100),
                         db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Top-risk files framed as predicted-incident candidates, with ranked
    root-cause factors and recommended preventive actions."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return incident_prediction.predicted_incidents(db, repo_id, limit=limit)


@router.get("/{repo_id}/predictions/hotspots", response_model=HotspotPredictionSectionOut)
def hotspot_predictions(repo_id: str, limit: int = Query(default=15, le=100),
                         db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Risk hotspots augmented with a churn-trend label (accelerating/steady/cooling/unknown)."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return incident_prediction.hotspot_predictions(db, repo_id, limit=limit)


@router.get("/{repo_id}/predictions/dependencies/risk", response_model=list[DependencyRiskOut])
def dependency_risk(repo_id: str, limit: int = Query(default=15, le=100),
                     db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Files ranked by dependents x failure probability — blast-radius-weighted risk."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return incident_prediction.dependency_risk_analysis(db, repo_id, limit=limit)


@router.get("/{repo_id}/predictions/trends", response_model=PredictionTrendsOut)
def prediction_trends(repo_id: str, weeks: int = Query(default=incident_prediction.TREND_WEEKS, ge=1, le=52),
                       db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Weekly commit-activity and bug-fix-flagged-commit trend, contributor
    trend, and the files whose churn is currently accelerating."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    trend = incident_prediction.commit_activity_trend(db, repo_id, weeks=weeks)
    return {
        "commit_activity": trend["points"],
        "commit_data_available": trend["commit_data_available"],
        "contributor_trend": incident_prediction.contributor_trend(db, repo_id),
        "accelerating_files": incident_prediction.accelerating_files(db, repo_id),
    }


@router.get("/{repo_id}/predictions/security", response_model=list[SecurityFindingOut])
def security_findings(repo_id: str, limit: int = Query(default=50, le=500),
                       db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Lexical scan for high-signal risky constructs (eval/exec, shell injection,
    insecure deserialization, weak hashing, hardcoded-looking secrets, string-built SQL)."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return incident_prediction.security_findings(db, repo_id, limit=limit)


@router.get("/{repo_id}/predictions/recommendations", response_model=list[PredictionRecommendationOut])
def prediction_recommendations(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Deterministic, factor-traceable recommendations: preventive actions,
    refactoring, testing, documentation, performance, and security."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return incident_prediction.prediction_recommendations(db, repo_id)
