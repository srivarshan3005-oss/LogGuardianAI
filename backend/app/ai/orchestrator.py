"""
The single entry point every AI-touching feature calls. No router or service
outside this package talks to a provider, the governance layer, or the
response contract directly — they call one of the functions below.

Flow for every request: classify -> redact -> resolve governance/consent ->
resolve provider order -> try providers in order -> normalize into the
AIResponseContract (where applicable) -> write an audit record -> return.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.ai.contracts import AIRequestContext, AIResponseContract
from app.ai.governance import audit as governance_audit
from app.ai.governance import classifier, consent
from app.ai.governance.redactor import redact
from app.ai.persistence import save_ai_response
from app.ai.providers.base import log_provider_error
from app.ai.providers.routing_policy import get_provider, resolve_order
from app.ai.reasoning import response_builder
from app.config import settings

logger = logging.getLogger("logguardian.ai")


def _governance_resolve(db: Session, organization_id: str | None) -> tuple[list[str] | None, bool]:
    org_settings = consent.get_org_ai_settings(db, organization_id)
    allowed_providers = consent.resolve_allowed_providers(org_settings)
    external_allowed = consent.resolve_external_ai_allowed(org_settings)
    return allowed_providers, external_allowed


def _resolve_user_override(db: Session, actor_user_id: str | None, *, external_allowed: bool) -> tuple[str, str] | None:
    """Resolves the acting user's personal 'Bring Your Own AI API Key'
    (see app/services/user_ai_settings.py), if any. Gated on the same
    `external_allowed` governance flag as every other external-provider
    call — a user's personal key can never be used to bypass their org's
    decision to disable external AI entirely; it can only substitute for
    the server-managed key when external AI is otherwise permitted."""
    if not external_allowed:
        return None
    from app.services import user_ai_settings
    return user_ai_settings.get_decrypted_key(db, actor_user_id)


async def _run_provider_chain(
    *, order: list[str], system: str, prompt: str, max_tokens: int, context: AIRequestContext,
    user_override: tuple[str, str] | None = None,
) -> tuple[str | None, str]:
    """Tries providers in order; returns (raw_text, provider_name_that_answered).
    Always eventually tries 'heuristic' since resolve_order() guarantees it's
    in the list — so raw_text may still be None only if even the heuristic
    provider had nothing usable for this context (e.g. missing data).

    If `user_override` is set (provider_name, plaintext_api_key), that
    provider is tried FIRST with the user's own key — even if the server
    has no key configured for it at all — before falling back to the
    normal, governance-resolved `order` below using server-managed keys.
    This never forces the app onto a user's key: on any failure/empty
    result it falls straight through to existing behavior unchanged."""
    tried: set[str] = set()
    if user_override:
        provider_name, api_key = user_override
        tried.add(provider_name)
        provider = get_provider(provider_name)
        try:
            raw_text = await provider.complete(
                system=system, prompt=prompt, max_tokens=max_tokens, context=context, api_key_override=api_key,
            )
        except Exception as exc:  # noqa: BLE001 - adapter misbehavior must never break the chain
            # A provider's complete() is contractually never supposed to
            # raise (see AIProvider.complete's docstring) — this is a
            # should-never-happen safety net for a bug in an adapter. Uses
            # the same leak-safe logger as every provider's own except
            # block rather than logger.exception(), because
            # logger.exception()'s traceback would render the exception's
            # str() form — which, for a Gemini adapter bug specifically,
            # can contain the request URL with the API key in it (see
            # log_provider_error's docstring for the confirmed case).
            log_provider_error(f"{provider_name} (user personal key, adapter contract violation)", exc)
            raw_text = None
        if raw_text:
            return raw_text, provider_name

    for provider_name in order:
        if provider_name in tried:
            continue
        provider = get_provider(provider_name)
        if not provider.is_configured():
            continue
        try:
            raw_text = await provider.complete(system=system, prompt=prompt, max_tokens=max_tokens, context=context)
        except Exception as exc:  # noqa: BLE001 - adapter misbehavior must never break the chain
            log_provider_error(f"{provider_name} (adapter contract violation)", exc)
            raw_text = None
        if raw_text:
            return raw_text, provider_name
    return None, "heuristic"


async def analyze_incident(
    db: Session,
    incident,
    related_services: list[str],
    *,
    organization_id: str | None = None,
    actor_user_id: str | None = None,
) -> AIResponseContract:
    context = AIRequestContext(
        task="analyze_incident",
        incident_id=incident.id,
        extra={"incident": incident, "related_services": related_services},
    )
    system, prompt = response_builder.build_incident_analysis_prompt(incident, related_services)

    allowed_providers, external_allowed = _governance_resolve(db, organization_id)
    order = resolve_order(allowed_providers=allowed_providers, external_ai_allowed=external_allowed)
    user_override = _resolve_user_override(db, actor_user_id, external_allowed=external_allowed)

    redacted_prompt, redactions = (redact(prompt) if settings.ai_redaction_enabled else (prompt, []))
    tags = classifier.classify(prompt)

    raw_text, provider_used = await _run_provider_chain(
        order=order, system=system, prompt=redacted_prompt, max_tokens=1200, context=context,
        user_override=user_override,
    )

    result: AIResponseContract | None = None
    if provider_used == "heuristic":
        result = response_builder.normalize_heuristic_analysis(raw_text, incident, external_ai_allowed=external_allowed)
    else:
        result = response_builder.normalize_llm_analysis(raw_text, provider_used)

    if result is None:
        # Absolute last resort: the heuristic provider itself failed to
        # produce usable output (should be effectively unreachable, since
        # heuristics.analyze_incident() is pure and always succeeds given a
        # real incident object — but never let this raise to the caller).
        raw_text, _ = await _run_provider_chain(
            order=["heuristic"], system=system, prompt=redacted_prompt, max_tokens=1200, context=context,
        )
        result = response_builder.normalize_heuristic_analysis(raw_text, incident, external_ai_allowed=external_allowed)

    governance_audit.record_ai_request(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        task="analyze_incident",
        provider_used=result.provider,
        classification_tags=tags,
        redactions_applied=redactions,
        external_ai_allowed=external_allowed,
        confidence_score=result.confidence_score,
        entity_type="incident",
        entity_id=incident.id,
    )
    return result


async def generate_runbook(
    db: Session,
    incident,
    analysis: dict,
    *,
    organization_id: str | None = None,
    actor_user_id: str | None = None,
) -> tuple[list[str], str, str]:
    """Returns (steps, source, provider)."""
    context = AIRequestContext(task="runbook", incident_id=incident.id, extra={"analysis": analysis})
    system = (
        "You are LogGuardian AI's runbook generator. You produce clear, ordered, "
        "on-call-ready troubleshooting runbooks as strict JSON."
    )
    prompt = (
        f'Generate a step-by-step troubleshooting runbook for an on-call engineer responding '
        f'to this incident. Respond ONLY with raw JSON: {{"steps": string[]}}. Each step should '
        f'be a single concrete, actionable instruction (5-9 steps total).\n\n'
        f"Incident: {incident.title} in {incident.service}\n"
        f"Root cause: {analysis.get('root_cause', '')}\n"
        f"Suggested fix: {analysis.get('fix', '')}"
    )

    allowed_providers, external_allowed = _governance_resolve(db, organization_id)
    order = resolve_order(allowed_providers=allowed_providers, external_ai_allowed=external_allowed)
    user_override = _resolve_user_override(db, actor_user_id, external_allowed=external_allowed)
    redacted_prompt, redactions = (redact(prompt) if settings.ai_redaction_enabled else (prompt, []))
    tags = classifier.classify(prompt)

    raw_text, provider_used = await _run_provider_chain(
        order=order, system=system, prompt=redacted_prompt, max_tokens=800, context=context,
        user_override=user_override,
    )

    from app.ai.utils import extract_json
    parsed = extract_json(raw_text) if provider_used != "heuristic" else extract_json(raw_text)
    steps = (parsed or {}).get("steps", [])
    source = "ai" if provider_used != "heuristic" else "heuristic"

    save_ai_response(
        db, organization_id=organization_id, user_id=actor_user_id, task="runbook",
        provider=provider_used, confidence_score=None,
        response_json={"steps": steps, "source": source, "provider": provider_used},
        entity_type="incident", entity_id=incident.id,
    )

    governance_audit.record_ai_request(
        db, organization_id=organization_id, actor_user_id=actor_user_id, task="runbook",
        provider_used=provider_used, classification_tags=tags, redactions_applied=redactions,
        external_ai_allowed=external_allowed, confidence_score=None,
        entity_type="incident", entity_id=incident.id,
    )
    return steps, source, provider_used


async def chat(
    db: Session,
    message: str,
    log_context: str,
    incident_summary: str,
    logs,
    incidents,
    *,
    organization_id: str | None = None,
    actor_user_id: str | None = None,
) -> tuple[str, str, str]:
    """Returns (reply, source, provider)."""
    context = AIRequestContext(
        task="chat",
        extra={"message": message, "logs": logs, "incidents": incidents},
    )
    system = (
        "You are LogGuardian AI, an incident-response assistant. Answer concisely and specifically "
        "using the provided log excerpt. Reference actual services, error types, or counts where "
        "relevant. Keep responses under 150 words unless asked for detail."
    )
    prompt = f"Log excerpt (most recent entries):\n{log_context}\n\nKnown incidents: {incident_summary or 'none'}\n\nQuestion: {message}"

    allowed_providers, external_allowed = _governance_resolve(db, organization_id)
    order = resolve_order(allowed_providers=allowed_providers, external_ai_allowed=external_allowed)
    user_override = _resolve_user_override(db, actor_user_id, external_allowed=external_allowed)
    redacted_prompt, redactions = (redact(prompt) if settings.ai_redaction_enabled else (prompt, []))
    tags = classifier.classify(prompt)

    raw_text, provider_used = await _run_provider_chain(
        order=order, system=system, prompt=redacted_prompt, max_tokens=500, context=context,
        user_override=user_override,
    )
    source = "ai" if provider_used != "heuristic" else "heuristic"

    save_ai_response(
        db, organization_id=organization_id, user_id=actor_user_id, task="chat",
        provider=provider_used, confidence_score=None,
        response_json={"message": message, "reply": raw_text or "", "source": source, "provider": provider_used},
    )

    governance_audit.record_ai_request(
        db, organization_id=organization_id, actor_user_id=actor_user_id, task="chat",
        provider_used=provider_used, classification_tags=tags, redactions_applied=redactions,
        external_ai_allowed=external_allowed, confidence_score=None,
    )
    return raw_text or "", source, provider_used


async def ask_repository_assistant(
    db: Session,
    repo,
    question: str,
    *,
    path: str | None = None,
    history: list[dict] | None = None,
    organization_id: str | None = None,
    actor_user_id: str | None = None,
) -> dict:
    """
    AI Repository Assistant Q&A. Builds a bounded context bundle (see
    app/services/repository_assistant.py::build_context — the "AI Context
    Builder", combining context graph, dependency graph, call graph,
    semantic search, and repository health), tries real AI providers first
    with that bundle embedded as prompt context, and falls back to a fully
    deterministic heuristic answer (also derived from the same bundle) when
    no provider is configured/allowed or the call fails/returns unusable
    output. Returns {"answer", "cited_files", "cited_symbols", "confidence",
    "source", "provider"}.
    """
    from app.ai.utils import extract_json
    from app.services import repository_assistant

    context_bundle = repository_assistant.build_context(db, repo.id, question=question, path=path)
    heuristic_result = repository_assistant.heuristic_answer(db, repo.id, question, context_bundle)

    context = AIRequestContext(
        task="repository_assistant",
        extra={"question": question, "heuristic_result": heuristic_result, "history": history or []},
    )
    system, prompt = repository_assistant.build_prompt(repo, question, context_bundle, history)

    allowed_providers, external_allowed = _governance_resolve(db, organization_id)
    order = resolve_order(allowed_providers=allowed_providers, external_ai_allowed=external_allowed)
    user_override = _resolve_user_override(db, actor_user_id, external_allowed=external_allowed)
    redacted_prompt, redactions = (redact(prompt) if settings.ai_redaction_enabled else (prompt, []))
    tags = classifier.classify(prompt)

    raw_text, provider_used = await _run_provider_chain(
        order=order, system=system, prompt=redacted_prompt, max_tokens=900, context=context,
        user_override=user_override,
    )

    if provider_used == "heuristic":
        result = dict(heuristic_result)
    else:
        parsed = extract_json(raw_text)
        if not parsed or "answer" not in parsed:
            # Provider returned unusable output — never surface a dead end,
            # fall back to the deterministic answer instead.
            result = dict(heuristic_result)
            provider_used = "heuristic"
        else:
            # The model was told to cite only paths/names already present in
            # the context bundle; resolve those back to real file/symbol ids
            # here rather than trusting whatever the model echoed, so a
            # citation can never point at something that isn't actually
            # indexed.
            valid_files = {f["path"]: f for f in heuristic_result["cited_files"]}
            for hit in context_bundle.get("semantic_hits", []):
                valid_files.setdefault(hit["path"], {"file_id": hit["file_id"], "path": hit["path"], "language": hit["language"]})
            if context_bundle.get("focused_file"):
                ff = context_bundle["focused_file"]
                valid_files.setdefault(ff["path"], {"file_id": ff["file_id"], "path": ff["path"], "language": ff.get("language", "")})
            valid_symbols = {s["name"]: s for s in heuristic_result["cited_symbols"]}

            cited_files = [valid_files[p] for p in parsed.get("cited_files", []) if p in valid_files]
            cited_symbols = [valid_symbols[n] for n in parsed.get("cited_symbols", []) if n in valid_symbols]
            result = {
                "answer": str(parsed.get("answer", "")).strip() or heuristic_result["answer"],
                "cited_files": cited_files or heuristic_result["cited_files"],
                "cited_symbols": cited_symbols or heuristic_result["cited_symbols"],
                "confidence": max(0, min(100, int(parsed.get("confidence", 70)))),
            }

    source = "ai" if provider_used != "heuristic" else "heuristic"
    result["source"] = source
    result["provider"] = provider_used

    evidence = [{"kind": "other", "reference": f["path"], "excerpt": ""} for f in result["cited_files"]]
    save_ai_response(
        db, organization_id=organization_id, user_id=actor_user_id, task="repository_assistant",
        provider=provider_used, confidence_score=result["confidence"],
        response_json={"question": question, **result},
        entity_type="repository", entity_id=repo.id, evidence=evidence,
    )
    governance_audit.record_ai_request(
        db, organization_id=organization_id, actor_user_id=actor_user_id, task="repository_assistant",
        provider_used=provider_used, classification_tags=tags, redactions_applied=redactions,
        external_ai_allowed=external_allowed, confidence_score=result["confidence"],
        entity_type="repository", entity_id=repo.id,
    )
    return result


async def enhance_comms(
    db: Session,
    template: str,
    channel: str,
    *,
    organization_id: str | None = None,
    actor_user_id: str | None = None,
) -> tuple[str | None, str]:
    """Returns (enhanced_message_or_None, provider). None means: no provider
    could/should enhance it — caller keeps the original template."""
    context = AIRequestContext(task="comms", extra={"template": template, "channel": channel})
    system = (
        "You are LogGuardian AI's communications assistant. You polish incident messages for tone "
        "and clarity without changing any facts."
    )
    prompt = (
        f"Rewrite this incident notification to sound natural and professional for the target "
        f"channel, keeping every fact identical (IDs, services, numbers, timings). Return ONLY the "
        f"rewritten message, no preamble, no markdown fences.\n\nChannel: {channel}\n\nOriginal:\n{template}"
    )

    allowed_providers, external_allowed = _governance_resolve(db, organization_id)
    order = resolve_order(allowed_providers=allowed_providers, external_ai_allowed=external_allowed)
    user_override = _resolve_user_override(db, actor_user_id, external_allowed=external_allowed)
    redacted_prompt, redactions = (redact(prompt) if settings.ai_redaction_enabled else (prompt, []))
    tags = classifier.classify(prompt)

    # Comms enhancement has no meaningful heuristic equivalent (see
    # heuristic_provider.py) — only try real AI providers here.
    ai_only_order = [p for p in order if p != "heuristic"]
    raw_text, provider_used = await _run_provider_chain(
        order=ai_only_order, system=system, prompt=redacted_prompt, max_tokens=600, context=context,
        user_override=user_override,
    )

    save_ai_response(
        db, organization_id=organization_id, user_id=actor_user_id, task="comms",
        provider=provider_used if raw_text else "none", confidence_score=None,
        response_json={"channel": channel, "enhanced_message": raw_text, "provider": provider_used if raw_text else "none"},
    )

    governance_audit.record_ai_request(
        db, organization_id=organization_id, actor_user_id=actor_user_id, task="comms",
        provider_used=provider_used if raw_text else "none", classification_tags=tags,
        redactions_applied=redactions, external_ai_allowed=external_allowed, confidence_score=None,
    )
    return raw_text, provider_used
