"""
Org-level AI Data Governance controls: which providers are allowed, whether
external AI is allowed at all, and consent tracking. Also exposes live
provider configuration status, useful for both the UI and for verifying
fallback behavior actually works.
"""
from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.ai.governance import consent
from app.ai.providers.routing_policy import PROVIDERS
from app.database import get_db
from app.models import Organization
from app.schemas import AIGovernanceSettingsOut, AIGovernanceSettingsUpdate, ProviderStatusOut
from app.security import get_current_user_obj, require_admin_obj
from app.services.seed_data import seed_default_organization

router = APIRouter(prefix="/api/settings/ai-governance", tags=["ai-governance"])
providers_router = APIRouter(prefix="/api/ai/providers", tags=["ai-governance"])


def _settings_out(org_settings: dict) -> AIGovernanceSettingsOut:
    return AIGovernanceSettingsOut(
        allow_external_ai=org_settings.get("allow_external_ai"),
        allowed_providers=org_settings.get("allowed_providers"),
        consent_given_at=org_settings.get("consent_given_at"),
        consent_given_by=org_settings.get("consent_given_by"),
        has_consent=consent.has_consent(org_settings),
        effective_external_ai_allowed=consent.resolve_external_ai_allowed(org_settings),
    )


@router.get("", response_model=AIGovernanceSettingsOut)
def get_settings(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    org_settings = consent.get_org_ai_settings(db, user.organization_id)
    return _settings_out(org_settings)


@router.patch("", response_model=AIGovernanceSettingsOut)
def update_settings(
    payload: AIGovernanceSettingsUpdate,
    db: Session = Depends(get_db),
    user=Depends(require_admin_obj),
):
    """Admin-only — matches the codebase's convention for other org-wide
    policy mutations (e.g. infrastructure connection create/update/delete
    in app/routers/infrastructure.py, which also require require_admin_obj).
    Whether external AI is allowed and which providers are permitted is
    organization-wide policy; a regular user in a shared org must not be
    able to change it for every other user in that org."""
    org = db.query(Organization).filter(Organization.id == user.organization_id).first()
    if org is None:
        # Defensive: every user is expected to have an organization from
        # Phase 1 onward, but never fail closed into 500 for a settings
        # update. Reuses the same canonical helper seeding uses, rather than
        # constructing an Organization inline with a hardcoded slug — doing
        # that previously risked a unique-constraint collision with the
        # already-seeded default org (both using slug="default").
        org = seed_default_organization(db)
        user.organization_id = org.id
        db.add(user)

    current = dict(org.ai_settings or {})
    if payload.reset_to_default:
        current["allow_external_ai"] = None
        current["allowed_providers"] = None
    if payload.allow_external_ai is not None:
        current["allow_external_ai"] = payload.allow_external_ai
    if payload.allowed_providers is not None:
        current["allowed_providers"] = payload.allowed_providers
    if payload.give_consent:
        current["consent_given_at"] = datetime.utcnow().isoformat()
        current["consent_given_by"] = user.id

    org.ai_settings = current
    db.add(org)
    db.commit()

    org_settings = consent.get_org_ai_settings(db, org.id)
    return _settings_out(org_settings)


@providers_router.get("/status", response_model=list[ProviderStatusOut])
def provider_status(user=Depends(get_current_user_obj)):
    """Live configuration status of every provider — lets an admin (and the
    UI) verify at a glance which providers are actually usable right now."""
    return [ProviderStatusOut(name=name, configured=provider.is_configured()) for name, provider in PROVIDERS.items()]
