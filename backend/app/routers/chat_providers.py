"""Chat provider catalog, health checks and connection tests (Milestone 1).

Nothing here ever returns an API key. `GET /models` is cheap (static metadata
plus a short-timeout local Ollama lookup); `GET /health` and `POST /test`
contact providers and are rate-limited.
"""
from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.ai.chat.engine import Attempt, stream_with_fallback
from app.ai.chat.providers.base import ChatProvider
from app.ai.chat.registry import CHAT_PROVIDERS
from app.ai.chat.runner import build_plan
from app.ai.chat.schema import ChatMessage, ModelInfo, ProviderError, StreamEvent
from app.ai.governance import audit as governance_audit
from app.config import settings
from app.database import get_db
from app.rate_limit import limiter
from app.schemas_chat import ProviderTestRequest
from app.security import get_current_user_obj

router = APIRouter(prefix="/api/ai/chat", tags=["ai-chat-providers"])

_MODELS_TIMEOUT = 3.0
_HEALTH_TIMEOUT = 8.0


def _model_dict(m: ModelInfo) -> dict:
    return {"id": m.id, "label": m.label, "streaming": m.streaming, "vision": m.vision, "tools": m.tools,
            "context_window": m.context_window, "notes": m.notes}


def _policy(db: Session, user) -> tuple[bool, list[str] | None, tuple[str, str] | None]:
    from app.ai.governance import consent
    org = consent.get_org_ai_settings(db, user.organization_id)
    external = consent.resolve_external_ai_allowed(org)
    personal = None
    if external:
        from app.services import user_ai_settings
        personal = user_ai_settings.get_decrypted_key(db, user.id)
    return external, consent.resolve_allowed_providers(org), personal


def _status_for(provider: ChatProvider, external: bool, allowed: list[str] | None,
                personal: tuple[str, str] | None) -> tuple[bool, bool, str, bool]:
    """-> (configured, permitted, reason, uses_personal_key)"""
    uses_personal = bool(personal and personal[0] == provider.name)
    configured = provider.is_configured() or uses_personal
    if provider.kind == "external" and not external:
        return configured, False, "External AI is disabled for your organization.", uses_personal
    if allowed is not None and provider.name not in allowed:
        return configured, False, "Not permitted by your organization's AI policy.", uses_personal
    if not configured:
        return configured, True, "Not configured on this server.", uses_personal
    return configured, True, "", uses_personal


@router.get("/models")
async def list_models(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    external, allowed, personal = _policy(db, user)

    async def one(p: ChatProvider) -> dict:
        configured, permitted, reason, uses_personal = _status_for(p, external, allowed, personal)
        models = p.static_models()
        warning = ""
        if p.name == "ollama" and configured and permitted:
            try:
                live = await asyncio.wait_for(p.list_models(None), timeout=_MODELS_TIMEOUT)
                models = live or models
            except (ProviderError, asyncio.TimeoutError) as exc:
                warning = exc.message if isinstance(exc, ProviderError) else "Ollama did not answer in time."
        return {
            "name": p.name, "label": p.label, "kind": p.kind, "configured": configured, "permitted": permitted,
            "available": configured and permitted, "reason": reason or warning, "default_model": p.default_model(),
            "uses_personal_key": uses_personal, "models": [_model_dict(m) for m in models],
        }

    providers = await asyncio.gather(*(one(p) for p in CHAT_PROVIDERS.values()))
    return {"providers": providers, "auto_order": settings.ai_chat_provider_order,
            "capability_note": "vision/tools are null when unknown; they are never guessed."}


@router.get("/health")
@limiter.limit(settings.rate_limit_chat_admin_ops)
async def provider_health(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Contacts each configured, permitted provider's model-listing endpoint
    (free; no tokens consumed) to confirm reachability and that the key works."""
    external, allowed, personal = _policy(db, user)

    async def one(p: ChatProvider) -> dict:
        configured, permitted, reason, uses_personal = _status_for(p, external, allowed, personal)
        base = {"name": p.name, "label": p.label, "kind": p.kind, "configured": configured, "permitted": permitted}
        if not (configured and permitted):
            return {**base, "reachable": None, "detail": reason}
        key = personal[1] if uses_personal else None
        try:
            h = await asyncio.wait_for(p.health(key), timeout=_HEALTH_TIMEOUT)
        except asyncio.TimeoutError:
            return {**base, "reachable": False, "detail": f"{p.label} did not answer within {_HEALTH_TIMEOUT:.0f}s."}
        return {**base, "reachable": h.reachable, "detail": h.detail, "model_count": len(h.models)}

    return {"providers": await asyncio.gather(*(one(p) for p in CHAT_PROVIDERS.values()))}


@router.post("/test")
@limiter.limit(settings.rate_limit_chat_admin_ops)
async def test_provider(request: Request, payload: ProviderTestRequest, db: Session = Depends(get_db),
                        user=Depends(get_current_user_obj)):
    """Sends one tiny real completion through the same governance-checked path as
    chat (uses your personal key if you saved one for that provider)."""
    if payload.provider not in CHAT_PROVIDERS:
        raise HTTPException(422, "unknown provider")
    probe = [ChatMessage("user", "Reply with the single word: ok")]
    plan = build_plan(db, user, probe, provider=payload.provider, model=payload.model, fallback=False)
    started = time.perf_counter()
    result: dict = {"provider": payload.provider, "ok": False, "model": None, "latency_ms": None, "error": None,
                    "error_kind": None, "reply_preview": None, "usage": None}
    if plan.blocked_reason is not None:
        result.update(error=plan.blocked_reason.message, error_kind=plan.blocked_reason.kind)
    else:
        att: Attempt = plan.attempts[0]
        result["model"] = att.model
        text, usage = [], None
        try:
            async for ev in stream_with_fallback([att], system="You are a connectivity test. Answer very briefly.", max_tokens=256):
                if isinstance(ev, StreamEvent) and ev.kind == "delta":
                    text.append(ev.text)
                elif isinstance(ev, StreamEvent) and ev.kind == "usage" and ev.usage:
                    usage = {"prompt_tokens": ev.usage.prompt_tokens, "completion_tokens": ev.usage.completion_tokens}
            joined = "".join(text).strip()
            if joined:
                result.update(ok=True, reply_preview=joined[:80], usage=usage)
            else:
                result.update(error="The provider connected but returned no text.", error_kind="unknown")
        except ProviderError as exc:
            result.update(error=exc.message, error_kind=exc.kind)
        result["latency_ms"] = int((time.perf_counter() - started) * 1000)
    governance_audit.record_ai_request(
        db, organization_id=user.organization_id, actor_user_id=user.id, task="provider_test",
        provider_used=payload.provider if result["ok"] else "none", classification_tags=[], redactions_applied=[],
        external_ai_allowed=plan.external_allowed, confidence_score=None,
        extra={"model": result["model"], "ok": result["ok"], "error_kind": result["error_kind"]},
    )
    return result
