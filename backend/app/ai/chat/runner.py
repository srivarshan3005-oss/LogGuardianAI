"""Runs one chat turn: governance -> provider selection -> streaming -> persistence -> audit.

Yields dicts {"event": name, "data": {...}} that the router serialises as SSE.
Events: provider, notice, delta, usage, done, error.

Persistence happens in `finally` so a client that disconnects (Stop button,
closed tab) still gets its partial answer saved with status "stopped".
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session
from sqlalchemy import text as sql_text

from app.ai.chat.context import MessageTooLongError, estimate_tokens, trim_history
from app.ai.chat.engine import Attempt, Sleep, stream_with_fallback
from app.ai.chat.prompts import build_system_prompt
from app.ai.chat.providers.base import ChatProvider
from app.ai.chat.registry import CHAT_PROVIDERS
from app.ai.chat.schema import ChatMessage, Notice, ProviderError, ProviderSelected, StreamEvent
from app.ai.governance import audit as governance_audit
from app.ai.governance import classifier, consent
from app.ai.governance.redactor import redact
from app.config import settings
from app.models import ChatConversation, ChatConversationMessage

logger = logging.getLogger("logguardian.ai.chat")

# Conversations with a generation currently in flight (single-process guard).
ACTIVE_CONVERSATIONS: set[str] = set()


@dataclass(frozen=True)
class UserView:
    """The only user attributes governance/planning needs (no ORM object crosses the stream)."""
    id: str
    organization_id: str | None


@dataclass
class Plan:
    attempts: list[Attempt] = field(default_factory=list)
    external_allowed: bool = True
    blocked_reason: ProviderError | None = None
    redactions: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    trimmed: int = 0


def _personal_key(db: Session, user, external_allowed: bool) -> tuple[str, str] | None:
    if not external_allowed:
        return None
    from app.services import user_ai_settings
    return user_ai_settings.get_decrypted_key(db, user.id)


def _provider_order(requested: str | None, personal: tuple[str, str] | None) -> list[str]:
    order = [n for n in settings.ai_chat_provider_order if n in CHAT_PROVIDERS]
    if requested:
        # The chosen provider first; the rest of the auto order is only used if fallback is requested.
        return [requested] + [n for n in order if n != requested]
    if personal and personal[0] in order:
        order.remove(personal[0])
        order.insert(0, personal[0])   # the user's own key is tried first, as in the one-shot layer
    return order


def build_plan(
    db: Session, user, history: list[ChatMessage], *, provider: str | None, model: str | None, fallback: bool,
    registry: dict[str, ChatProvider] | None = None, system_extra: str = "",
) -> Plan:
    """Applies governance and returns the ordered attempts. Never raises for policy
    outcomes: they come back as plan.blocked_reason so they can be audited and shown."""
    registry = registry if registry is not None else CHAT_PROVIDERS
    org_settings = consent.get_org_ai_settings(db, user.organization_id)
    external_allowed = consent.resolve_external_ai_allowed(org_settings)
    allowed_names = consent.resolve_allowed_providers(org_settings)
    personal = _personal_key(db, user, external_allowed)
    plan = Plan(external_allowed=external_allowed)
    plan.tags = classifier.classify("\n".join(m.content for m in history))

    explicit = provider is not None
    names = _provider_order(provider, personal)
    candidates: list[tuple[ChatProvider, str | None]] = []
    first_block: ProviderError | None = None
    for name in names:
        prov = registry.get(name)
        if prov is None:
            first_block = first_block or ProviderError("not_configured", f"Unknown provider '{name}'.")
            continue
        key_override = personal[1] if (personal and personal[0] == name) else None
        if not (prov.is_configured() or key_override):
            first_block = first_block or ProviderError("not_configured", f"{prov.label} is not configured on this server.")
            continue
        if prov.kind == "external" and not external_allowed:
            first_block = first_block or ProviderError(
                "blocked", "Your organization has disabled external AI providers. Use a local model instead.")
            continue
        if allowed_names is not None and name not in allowed_names:
            first_block = first_block or ProviderError("blocked", f"{prov.label} is not permitted by your organization's AI policy.")
            continue
        candidates.append((prov, key_override))

    if not candidates:
        plan.blocked_reason = first_block or ProviderError(
            "not_configured",
            "No AI provider is available. Enable a local model (Ollama) or add an API key — see docs/AI_PROVIDERS.md.")
        return plan
    if explicit and not fallback:
        candidates = candidates[:1]

    # Use advertised model-specific context windows when available, capped by
    # the deployment budget. If metadata is unknown, retain the configured cap.
    system_tokens = estimate_tokens(build_system_prompt() + ("\n" + system_extra if system_extra else ""))
    model_choices = []
    has_images = any(m.images for m in history)
    for prov, key_override in candidates:
        use_model = model if (explicit and model and prov.name == provider) else prov.default_model()
        if has_images:
            from app.services.multimodal import vision_capability
            if not vision_capability(prov.name, use_model):
                first_block = first_block or ProviderError(
                    "blocked", f"{prov.label} model '{use_model}' has no verified vision capability. Select a verified vision model or remove the image.")
                continue
        advertised = next((m.context_window for m in prov.static_models() if m.id == use_model and m.context_window), None)
        model_choices.append((prov, key_override, use_model, min(settings.chat_max_context_tokens, advertised) if advertised else settings.chat_max_context_tokens))
    if not model_choices:
        plan.blocked_reason = first_block or ProviderError("not_configured", "No configured provider supports this request.")
        return plan
    effective_budget = min(x[3] for x in model_choices)
    kept, dropped = trim_history(history, effective_budget, reserved_tokens=system_tokens + settings.chat_max_output_tokens // 4)
    plan.trimmed = dropped

    redacted: tuple[list[ChatMessage], list[str]] | None = None
    for prov, key_override, use_model, _ in model_choices:
        if prov.kind == "external" and settings.ai_redaction_enabled:
            if redacted is None:
                msgs, names_applied = [], []
                for m in kept:
                    text, applied = redact(m.content)
                    msgs.append(ChatMessage(m.role, text, m.images))
                    names_applied.extend(applied)
                redacted = (msgs, sorted(set(names_applied)))
            send = tuple(redacted[0])
        else:
            send = tuple(kept)
        plan.attempts.append(Attempt(prov, use_model, key_override, send))
    plan.redactions = redacted[1] if redacted else []
    return plan


def _save_assistant(db_factory: Callable[[], Session], *, conversation_id: str, message_id: str, text: str, status: str,
                    provider: str | None, model: str | None, prompt_tokens, completion_tokens, error_kind: str | None) -> dict | None:
    db = db_factory()
    try:
        conv = db.get(ChatConversation, conversation_id)
        if conv is None:
            return None   # conversation was deleted while streaming
        msg = None
        if text:
            msg = ChatConversationMessage(
                id=message_id, conversation_id=conversation_id, role="assistant", content=text, status=status,
                provider=provider, model=model, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
                error_kind=error_kind,
            )
            db.add(msg)
        if provider:
            conv.last_provider, conv.last_model = provider, model
        conv.updated_at = datetime.utcnow()
        db.commit()
        if msg is None:
            return None
        db.refresh(msg)
        return message_dict(msg)
    except Exception:  # noqa: BLE001 - persistence trouble must not mask the original outcome
        logger.exception("failed to persist assistant message for %s", conversation_id)
        db.rollback()
        return None
    finally:
        db.close()


def message_dict(m: ChatConversationMessage) -> dict:
    return {
        "id": m.id, "role": m.role, "content": m.content, "status": m.status, "provider": m.provider,
        "model": m.model, "prompt_tokens": m.prompt_tokens, "completion_tokens": m.completion_tokens,
        "error_kind": m.error_kind, "created_at": m.created_at.isoformat() + "Z" if m.created_at else None,
    }


async def run_turn(
    *, db_factory: Callable[[], Session], user_id: str, organization_id: str | None, conversation_id: str,
    history: list[ChatMessage], provider: str | None, model: str | None, fallback: bool, assistant_message_id: str,
    sleep: Sleep = asyncio.sleep, registry: dict[str, ChatProvider] | None = None,
    system_extra: str = "", notices: list[str] | None = None, audit_extra: dict | None = None,
) -> AsyncIterator[dict]:
    lock_connection = None
    distributed_lock = False
    from app.database import engine
    if engine.dialect.name == "postgresql":
        lock_connection = engine.connect()
        try:
            distributed_lock = bool(lock_connection.execute(
                sql_text("SELECT pg_try_advisory_lock(hashtextextended(:conversation_id, 0))"),
                {"conversation_id": conversation_id},
            ).scalar())
        except Exception as exc:
            lock_connection.close()
            lock_connection = None
            logger.error("conversation lock backend unavailable: %s", type(exc).__name__)
            yield {"event": "error", "data": {"kind": "lock_unavailable", "message": "Conversation concurrency protection is unavailable. Please retry."}}
            return
        if not distributed_lock:
            lock_connection.close()
            yield {"event": "error", "data": {"kind": "busy", "message": "This conversation is already generating a response."}}
            return
    elif conversation_id in ACTIVE_CONVERSATIONS:
        yield {"event": "error", "data": {"kind": "busy", "message": "This conversation is already generating a response."}}
        return
    ACTIVE_CONVERSATIONS.add(conversation_id)

    text_parts: list[str] = []
    status = "stopped"       # overwritten on success/error; stays "stopped" if cancelled
    error_kind: str | None = None
    used_provider = used_model = None
    prompt_tokens = completion_tokens = None
    external_allowed = True
    redactions: list[str] = []
    tags: list[str] = []
    blocked = False
    saved: dict | None = None
    try:
        # Governance + planning use a short-lived session of their own.
        gdb = db_factory()
        try:
            plan = build_plan(gdb, UserView(user_id, organization_id), history,
                              provider=provider, model=model, fallback=fallback, registry=registry, system_extra=system_extra)
        except MessageTooLongError as exc:
            status, error_kind, blocked = "error", "bad_request", True
            yield {"event": "error", "data": {"kind": "bad_request", "message": str(exc)}}
            return
        finally:
            gdb.close()
        external_allowed, redactions, tags = plan.external_allowed, plan.redactions, plan.tags

        if plan.blocked_reason is not None:
            status, error_kind, blocked = "error", plan.blocked_reason.kind, True
            yield {"event": "error", "data": {"kind": plan.blocked_reason.kind, "message": plan.blocked_reason.message}}
            return
        for text in notices or []:
            yield {"event": "notice", "data": {"text": text}}
        if plan.trimmed:
            yield {"event": "notice", "data": {"text": f"Older messages were left out ({plan.trimmed}) to fit the model's context budget."}}

        try:
            safe_system_extra = system_extra
            if system_extra and settings.ai_redaction_enabled:
                # Summaries and saved memory are subject to the same external-provider redaction.
                safe_system_extra, extra_redactions = redact(system_extra)
                redactions = sorted(set(redactions + extra_redactions))
            async for ev in stream_with_fallback(
                plan.attempts, system=build_system_prompt() + ("\n" + safe_system_extra if safe_system_extra else ""), max_tokens=settings.chat_max_output_tokens, sleep=sleep,
            ):
                if isinstance(ev, ProviderSelected):
                    used_provider, used_model = ev.provider, ev.model
                    text_parts.clear()   # a fresh attempt starts from nothing (engine only retries pre-output)
                    yield {"event": "provider", "data": {"provider": ev.provider, "model": ev.model, "kind": ev.kind}}
                elif isinstance(ev, Notice):
                    yield {"event": "notice", "data": {"text": ev.text}}
                elif isinstance(ev, StreamEvent) and ev.kind == "delta":
                    text_parts.append(ev.text)
                    yield {"event": "delta", "data": {"text": ev.text}}
                elif isinstance(ev, StreamEvent) and ev.kind == "usage" and ev.usage:
                    prompt_tokens, completion_tokens = ev.usage.prompt_tokens, ev.usage.completion_tokens
                    yield {"event": "usage", "data": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}}
            status = "complete"
            if not text_parts:
                status, error_kind = "error", "unknown"
                yield {"event": "error", "data": {"kind": "unknown", "message": "The model returned an empty response."}}
                return
        except ProviderError as exc:
            status, error_kind = "error", exc.kind
            partial = "".join(text_parts)
            saved = _save_assistant(
                db_factory, conversation_id=conversation_id, message_id=assistant_message_id, text=partial, status="error",
                provider=used_provider, model=used_model, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
                error_kind=exc.kind,
            )
            yield {"event": "error", "data": {"kind": exc.kind, "message": exc.message, "partial": bool(partial),
                                              "message_id": saved["id"] if saved else None}}
            return

        saved = _save_assistant(
            db_factory, conversation_id=conversation_id, message_id=assistant_message_id, text="".join(text_parts),
            status="complete", provider=used_provider, model=used_model, prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens, error_kind=None,
        )
        yield {"event": "done", "data": {"message": saved, "provider": used_provider, "model": used_model}}
    finally:
        ACTIVE_CONVERSATIONS.discard(conversation_id)
        if lock_connection is not None:
            try:
                lock_connection.execute(
                    sql_text("SELECT pg_advisory_unlock(hashtextextended(:conversation_id, 0))"),
                    {"conversation_id": conversation_id},
                )
            except Exception as exc:
                logger.warning("conversation lock release failed: %s", type(exc).__name__)
            finally:
                lock_connection.close()
        partial = "".join(text_parts)
        if status == "stopped" and not blocked:
            # Cancelled mid-flight (Stop / disconnect): keep whatever was generated.
            _save_assistant(
                db_factory, conversation_id=conversation_id, message_id=assistant_message_id, text=partial, status="stopped",
                provider=used_provider, model=used_model, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
                error_kind=None,
            )
        _audit(db_factory, organization_id, user_id, conversation_id, used_provider, used_model, tags, redactions,
               external_allowed, status, error_kind, prompt_tokens, completion_tokens, bool(partial), audit_extra)


def _audit(db_factory, organization_id, user_id, conversation_id, provider, model, tags, redactions, external_allowed,
           status, error_kind, prompt_tokens, completion_tokens, had_output, audit_extra=None) -> None:
    db = db_factory()
    try:
        governance_audit.record_ai_request(
            db, organization_id=organization_id, actor_user_id=user_id, task="universal_chat",
            provider_used=provider or "none", classification_tags=tags, redactions_applied=redactions,
            external_ai_allowed=external_allowed, confidence_score=None, entity_type="chat_conversation",
            entity_id=conversation_id,
            extra={"model": model, "status": status, "error_kind": error_kind, "prompt_tokens": prompt_tokens,
                   "completion_tokens": completion_tokens, "had_output": had_output, **(audit_extra or {})},
        )
    except Exception:  # noqa: BLE001
        logger.exception("failed to write chat audit record")
        db.rollback()
    finally:
        db.close()
