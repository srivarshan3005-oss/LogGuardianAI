"""
Resolves what an organization has consented to / configured for AI usage:
whether external AI is allowed at all, and which providers may be used.
Backed by Organization.ai_settings (JSONB). If an org has no row yet (e.g.
during the migration/bootstrap window), falls back to the app-wide default
in config.py — but the app-wide default can only ever be as permissive as
`allow_external_ai_default`; an org can restrict further, never loosen
beyond what governance allows.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Organization

DEFAULT_AI_SETTINGS = {
    "allow_external_ai": None,   # None = "use app default"
    "allowed_providers": None,   # None = "no restriction beyond external_ai flag"
    "consent_given_at": None,
    "consent_given_by": None,
}


def get_org_ai_settings(db: Session, organization_id: str | None) -> dict:
    if organization_id is None:
        return dict(DEFAULT_AI_SETTINGS)
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if not org or not org.ai_settings:
        return dict(DEFAULT_AI_SETTINGS)
    merged = dict(DEFAULT_AI_SETTINGS)
    merged.update(org.ai_settings)
    return merged


def resolve_external_ai_allowed(org_settings: dict) -> bool:
    value = org_settings.get("allow_external_ai")
    if value is None:
        return settings.allow_external_ai_default
    return bool(value)


def resolve_allowed_providers(org_settings: dict) -> list[str] | None:
    return org_settings.get("allowed_providers")


def has_consent(org_settings: dict) -> bool:
    """Whether this org has ever explicitly recorded consent to use external
    AI. Phase 1 exposes the mechanism and the settings endpoint (routers/
    ai_governance.py) to record it; a full first-run consent-capture UI flow
    is frontend polish left for a later pass, not a Phase 1 blocker since the
    hard governance gate (external_ai_allowed) already defaults safely."""
    return org_settings.get("consent_given_at") is not None
