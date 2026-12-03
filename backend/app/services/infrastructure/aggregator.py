"""
Central Infrastructure Intelligence aggregator. Normalizes live
Docker/Kubernetes/CI-CD collection plus stored InfrastructureEvents into one
dashboard payload, and builds the deployment timeline by correlating
InfrastructureEvents with the *existing* Commit History, Repository Diff,
and Incident Prediction services — no independent analysis logic lives
here, only orchestration and normalization, matching the pattern
app.services.multi_agent already uses (SharedContext over existing
services).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Incident, InfrastructureConnection, Repository
from app.services import incident_prediction
from app.services.infrastructure import cicd_collector, connections as conn_service, docker_collector, events as events_service, kubernetes_collector

CORRELATION_WINDOW_HOURS = 6  # infra events within this window of a deployment are considered related


async def _collect_for_type(db: Session, organization_id: str, connection_type: str) -> list[dict]:
    conns = [
        c for c in conn_service.list_connections(db, organization_id)
        if c.connection_type == connection_type and c.enabled
    ]
    results = []
    for c in conns:
        if connection_type == "docker":
            payload = await docker_collector.collect(c)
        elif connection_type == "kubernetes":
            payload = await kubernetes_collector.collect(c)
        else:
            payload = await cicd_collector.collect(c)
        payload["connection_id"] = c.id
        payload["connection_name"] = c.name
        results.append(payload)
    return results


async def docker_overview(db: Session, organization_id: str) -> dict:
    results = await _collect_for_type(db, organization_id, "docker")
    return _merge_source(results, item_keys=("containers", "risks"))


async def kubernetes_overview(db: Session, organization_id: str) -> dict:
    results = await _collect_for_type(db, organization_id, "kubernetes")
    return _merge_source(results, item_keys=("pods", "deployments", "risks"))


async def cicd_overview(db: Session, organization_id: str) -> dict:
    conns = [
        c for c in conn_service.list_connections(db, organization_id)
        if c.connection_type in ("github_actions", "gitlab_ci", "jenkins") and c.enabled
    ]
    per_connection = []
    for c in conns:
        payload = await cicd_collector.collect(c)
        payload["connection_id"] = c.id
        payload["connection_name"] = c.name
        payload["connection_type"] = c.connection_type
        per_connection.append(payload)
    return _merge_source(per_connection, item_keys=("runs",))


def _merge_source(per_connection_results: list[dict], item_keys: tuple[str, ...]) -> dict:
    """Combines a list of per-connection collector payloads into one
    summary, without hiding which individual connection is unavailable."""
    if not per_connection_results:
        return {"status": "unavailable", "detail": "No connections configured.", "connections": []}

    merged: dict = {"connections": per_connection_results}
    any_connected = any(r.get("status") == "connected" for r in per_connection_results)
    all_unavailable = all(r.get("status") != "connected" for r in per_connection_results)

    for key in item_keys:
        merged[key] = [
            item for r in per_connection_results if r.get("status") == "connected" for item in r.get(key, [])
        ]

    merged["status"] = "unavailable" if all_unavailable else ("connected" if any_connected else "degraded")
    return merged


async def infrastructure_overview(db: Session, organization_id: str) -> dict:
    """Top-level dashboard payload: per-source status, connected/unavailable
    counts, active incidents (reusing Incident/Incident Prediction, not
    duplicating it), recent deployments, and recent infra failures."""
    all_conns = conn_service.list_connections(db, organization_id)
    docker = await docker_overview(db, organization_id)
    kubernetes = await kubernetes_overview(db, organization_id)
    cicd = await cicd_overview(db, organization_id)

    connected_sources = sum(1 for c in all_conns if c.status == "connected")
    unavailable_sources = sum(1 for c in all_conns if c.status in ("unavailable", "invalid"))

    active_incidents = (
        db.query(Incident)
        .filter(Incident.organization_id == organization_id, Incident.status == "open")
        .count()
    )

    recent_events, _total = events_service.list_events(db, organization_id, limit=10)
    recent_failures, _total_f = events_service.list_events(
        db, organization_id, severity="critical", limit=10,
    )
    recent_deployments, _total_d = events_service.list_events(
        db, organization_id, event_type="deployment", limit=10,
    )

    return {
        "connected_sources": connected_sources,
        "unavailable_sources": unavailable_sources,
        "total_connections": len(all_conns),
        "docker": docker,
        "kubernetes": kubernetes,
        "cicd": cicd,
        "active_incidents": active_incidents,
        "recent_events": [events_service.serialize_event(e) for e in recent_events],
        "recent_failures": [events_service.serialize_event(e) for e in recent_failures],
        "recent_deployments": [events_service.serialize_event(e) for e in recent_deployments],
    }


def deployment_timeline(db: Session, organization_id: str, *, repository_id: str | None = None, limit: int = 30) -> list[dict]:
    """Unified timeline: each entry is a deployment InfrastructureEvent
    enriched with its correlated commit (via commit_sha, when present),
    the repository's current risk score (Incident Prediction, unchanged),
    and any infra events that occurred within CORRELATION_WINDOW_HOURS
    after it — never a causal claim, only correlated evidence."""
    deployments, _total = events_service.list_events(
        db, organization_id, event_type="deployment", repository_id=repository_id, limit=limit,
    )
    timeline = []
    for dep in deployments:
        entry = events_service.serialize_event(dep)
        entry["correlated_events"] = _correlated_events(db, dep)
        entry["repository_risk"] = None
        if dep.repository_id:
            repo = db.query(Repository).filter(Repository.id == dep.repository_id).first()
            if repo:
                try:
                    entry["repository_risk"] = incident_prediction.repository_risk_score(db, repo.id)
                except Exception:  # noqa: BLE001 - correlation is best-effort, never blocks the timeline
                    entry["repository_risk"] = None
        timeline.append(entry)
    return timeline


def _correlated_events(db, deployment) -> list[dict]:
    from app.models import InfrastructureEvent

    window_end = deployment.occurred_at + timedelta(hours=CORRELATION_WINDOW_HOURS)
    related = (
        db.query(InfrastructureEvent)
        .filter(
            InfrastructureEvent.organization_id == deployment.organization_id,
            InfrastructureEvent.id != deployment.id,
            InfrastructureEvent.occurred_at >= deployment.occurred_at,
            InfrastructureEvent.occurred_at <= window_end,
        )
        .order_by(InfrastructureEvent.occurred_at.asc())
        .limit(25)
        .all()
    )
    return [events_service.serialize_event(e) for e in related]


def correlate_deployment_with_incident(db: Session, deployment_event_id: str, organization_id: str) -> dict:
    """Evidence-based correlation for a single deployment: its commit (if
    known), the repository's current module risk scores, and predicted
    incidents for the affected repository — all pulled straight from the
    existing Incident Prediction service. Returns evidence, never an
    unsupported causal claim."""
    from app.models import InfrastructureEvent

    dep = (
        db.query(InfrastructureEvent)
        .filter(InfrastructureEvent.id == deployment_event_id, InfrastructureEvent.organization_id == organization_id)
        .first()
    )
    if not dep:
        return {"found": False}

    result = {
        "found": True,
        "deployment": events_service.serialize_event(dep),
        "correlated_infrastructure_events": _correlated_events(db, dep),
        "predicted_incidents": [],
        "risky_modules": [],
        "evidence": [],
    }

    if dep.commit_sha:
        result["evidence"].append(f"Deployment is linked to commit {dep.commit_sha[:12]}.")
    if dep.repository_id:
        try:
            predicted = incident_prediction.predicted_incidents(db, dep.repository_id, limit=5)
            modules = incident_prediction.module_risk_scores(db, dep.repository_id)[:5]
            result["predicted_incidents"] = predicted
            result["risky_modules"] = modules
            if predicted:
                result["evidence"].append(
                    f"Repository has {len(predicted)} existing predicted-incident candidate(s) "
                    "independent of this deployment — see predicted_incidents for detail."
                )
        except Exception:  # noqa: BLE001 - correlation is additive, never blocks returning the deployment itself
            pass

    if result["correlated_infrastructure_events"]:
        failing = [e for e in result["correlated_infrastructure_events"] if e["severity"] == "critical"]
        if failing:
            result["evidence"].append(
                f"{len(failing)} critical infrastructure event(s) occurred within "
                f"{CORRELATION_WINDOW_HOURS}h after this deployment."
            )

    return result
