"""
Backward-compatible wrapper. Phase 1 moved the real implementation into
app/ai/ (a proper provider-abstraction + governance layer, supporting
Claude/OpenAI/Gemini/heuristic, not just Claude). This module exists so any
code that still imports `app.services.ai_service` with the original function
signatures keeps working unmodified — the three routers that used to call
these functions directly now call app.ai.orchestrator instead, since they
have a `db` session available and can pass it straight through; this wrapper
is for callers that don't, and opens a short-lived session internally.

New code should call app.ai.orchestrator directly, not this module.
"""
from __future__ import annotations

from app.ai import orchestrator
from app.ai.utils import extract_json as extract_json  # re-exported, unchanged behavior
from app.database import SessionLocal


async def ai_analyze_incident(incident, related_services: list[str], db=None) -> dict | None:
    """Preserves the original signature/return shape (a flat dict, not the
    full AIResponseContract) for any external caller relying on it."""
    owns_session = db is None
    db = db or SessionLocal()
    try:
        result = await orchestrator.analyze_incident(db, incident, related_services)
        if result is None:
            return None
        # recovery_steps predates the AIResponseContract (which doesn't carry
        # it) — recomputed deterministically here, same fix applied in
        # routers/analysis.py, so this compat path doesn't silently regress
        # to an always-empty list for anyone still calling it directly.
        from app.services import heuristics
        recovery_steps = heuristics.analyze_incident(incident, related_services).get("recovery_steps", [])
        return {
            "root_cause": result.root_cause,
            "severity": incident.severity,
            "business_impact": result.business_impact,
            "affected_services": [incident.service, *related_services],
            "fix": result.recommended_fix,
            "code_suggestion": result.code_suggestion,
            "prevention": result.prevention_strategy,
            "recovery_steps": recovery_steps,
            "eta": result.estimated_fix_time,
            "confidence": result.confidence_score,
            "source": result.source,
        }
    finally:
        if owns_session:
            db.close()


async def ai_generate_runbook(incident, analysis: dict, db=None) -> list[str] | None:
    owns_session = db is None
    db = db or SessionLocal()
    try:
        steps, source, _provider = await orchestrator.generate_runbook(db, incident, analysis)
        return steps or None
    finally:
        if owns_session:
            db.close()


async def ai_chat(message: str, log_context: str, incident_summary: str, db=None) -> str | None:
    owns_session = db is None
    db = db or SessionLocal()
    try:
        reply, _source, _provider = await orchestrator.chat(db, message, log_context, incident_summary, [], [])
        # Always return whatever was actually produced (AI or heuristic) —
        # discarding a valid heuristic-sourced reply here would silently
        # waste a real answer the orchestrator already computed.
        return reply or None
    finally:
        if owns_session:
            db.close()


async def ai_enhance_message(template: str, channel: str, db=None) -> str | None:
    owns_session = db is None
    db = db or SessionLocal()
    try:
        enhanced, _provider = await orchestrator.enhance_comms(db, template, channel)
        return enhanced
    finally:
        if owns_session:
            db.close()
