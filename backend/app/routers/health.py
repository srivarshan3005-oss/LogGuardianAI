from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import SystemHealthOut
from app.security import get_current_user
from app.services import system_health

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def liveness():
    """Unauthenticated liveness check — for load balancers / uptime monitors.

    Deliberately does not touch the database, an AI provider, or any other
    dependency: liveness answers "is this process up and able to serve
    requests", not "are all dependencies healthy". A degraded database or a
    missing AI provider key must never cause an orchestrator to kill and
    restart an otherwise-healthy process.
    """
    return {"status": "ok"}


@router.get("/health/ready")
def readiness(response: Response, db: Session = Depends(get_db)):
    """Unauthenticated readiness check — for orchestrator readiness probes
    (Kubernetes readinessProbe, load balancer health checks, Docker Compose
    `depends_on: condition: service_healthy`, etc).

    Unlike /api/health/system this requires no auth (an orchestrator can't
    hold a user JWT) and only checks the one dependency that must be up for
    this service to usefully answer requests: the database. AI provider
    availability and infrastructure collector availability are reported by
    /api/health/system instead — an unconfigured/unreachable AI provider or
    external CI/CD system is an expected, non-fatal degraded state, not a
    reason to pull this instance out of rotation.
    """
    db_check = system_health.check_database(db)
    ready = db_check["status"] != "unhealthy"
    if not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready else "not_ready",
        "database": db_check,
    }


@router.get("/health/system", response_model=SystemHealthOut)
def system_health_endpoint(db: Session = Depends(get_db), user: str = Depends(get_current_user)):
    """
    Real system metrics for the System Health page: host CPU/memory/disk via
    psutil, live database latency via an actual SELECT 1 against the
    configured database, recent API request latency, process uptime, and the
    real status of every component this app is actually built from
    (database, each configured AI provider, the workflow scheduler, the rate
    limiter) — no random values, no fabricated/unrelated services.
    """
    return system_health.get_system_health(db)
