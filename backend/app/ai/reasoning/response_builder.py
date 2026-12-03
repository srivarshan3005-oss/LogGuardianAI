"""
Builds the prompt asking an LLM provider for the full AIResponse contract
(for incident analysis, the platform's primary "explain what happened"
surface), and normalizes whatever comes back — from any provider, including
the heuristic engine — into a single, validated AIResponseContract. This is
the piece that actually makes "every AI answer includes evidence, confidence,
reasoning, assumptions, limitations" true, rather than just a schema that
happens to have those fields.
"""
from __future__ import annotations

from app.ai.contracts import AIResponseContract, EvidenceItem
from app.ai.utils import extract_json

_ANALYSIS_JSON_SHAPE = """{
  "what_happened": string,
  "why_it_happened": string,
  "root_cause": string,
  "evidence": [{"kind": "log"|"incident"|"knowledge_base"|"prior_analysis"|"other", "reference": string, "excerpt": string}],
  "confidence_score": number (0-100),
  "reasoning_summary": string,
  "assumptions": string[],
  "limitations": string[],
  "business_impact": string,
  "technical_impact": string,
  "recommended_fix": string,
  "alternative_fixes": string[],
  "code_suggestion": string,
  "prevention_strategy": string,
  "estimated_fix_time": string,
  "difficulty_level": "trivial"|"easy"|"moderate"|"hard"|"expert"
}"""


def build_incident_analysis_prompt(incident, related_services: list[str]) -> tuple[str, str]:
    system = (
        "You are LogGuardian AI, an expert SRE assistant. You analyze production "
        "log incidents and respond ONLY with raw JSON matching the exact requested "
        "shape — no markdown, no preamble. You never invent facts you cannot "
        "support from the incident data given to you; anything you are not certain "
        "of belongs in 'assumptions' or 'limitations', not stated as fact."
    )
    prompt = f"""Analyze this log incident and respond ONLY with raw JSON in this exact shape:
{_ANALYSIS_JSON_SHAPE}

Guidance:
- "what_happened" is a plain factual description of the observed failure.
- "why_it_happened" is your causal explanation; "root_cause" is the concise underlying cause.
- "evidence" should cite concrete details from the incident data below (e.g. the sample log line, the service name, the occurrence count) — not generic statements.
- "reasoning_summary" is a short, human-readable explanation of how you reached this conclusion (visible to the engineer, not hidden).
- "assumptions" lists anything you inferred rather than directly observed in the data given.
- "limitations" lists what you could NOT determine from the information available (e.g. "no stack trace was provided").
- "estimated_fix_time" is a short range like "15-30 min".

Incident:
Service: {incident.service}
Severity: {incident.severity}
Occurrences: {incident.count}
Sample log: {incident.sample_raw}
Related services: {", ".join(related_services)}"""
    return system, prompt


def normalize_llm_analysis(raw_text: str | None, provider: str) -> AIResponseContract | None:
    """Parses an LLM provider's raw text response into the contract. Returns
    None if the response couldn't be parsed at all (caller falls back)."""
    parsed = extract_json(raw_text)
    if not parsed:
        return None

    evidence = [
        EvidenceItem(**e) if isinstance(e, dict) else EvidenceItem(reference=str(e))
        for e in parsed.get("evidence", [])
    ]

    return AIResponseContract(
        what_happened=parsed.get("what_happened", parsed.get("root_cause", "")),
        why_it_happened=parsed.get("why_it_happened", ""),
        root_cause=parsed.get("root_cause", ""),
        evidence=evidence,
        confidence_score=int(parsed.get("confidence_score", parsed.get("confidence", 70)) or 70),
        reasoning_summary=parsed.get("reasoning_summary", "No reasoning summary was returned by the provider."),
        assumptions=parsed.get("assumptions", []),
        limitations=parsed.get("limitations", []),
        business_impact=parsed.get("business_impact", ""),
        technical_impact=parsed.get("technical_impact", ""),
        recommended_fix=parsed.get("recommended_fix", parsed.get("fix", "")),
        alternative_fixes=parsed.get("alternative_fixes", []),
        code_suggestion=parsed.get("code_suggestion", ""),
        prevention_strategy=parsed.get("prevention_strategy", parsed.get("prevention", "")),
        related_incidents=parsed.get("related_incidents", []),
        related_documentation=parsed.get("related_documentation", []),
        estimated_fix_time=parsed.get("estimated_fix_time", parsed.get("eta", "")),
        difficulty_level=parsed.get("difficulty_level", "moderate"),
        source="ai",
        provider=provider,
    )


def normalize_heuristic_analysis(raw_text: str | None, incident, *, external_ai_allowed: bool = True) -> AIResponseContract | None:
    """Upgrades the deterministic heuristic engine's basic output into the
    full contract, with honest, heuristic-specific reasoning/assumptions/
    limitations rather than pretending it reasoned the way an LLM would.
    `external_ai_allowed` lets the assumption text accurately distinguish
    "no provider was configured" from "governance blocked external AI for
    this organization" — stating the wrong one would itself be an invented
    fact, which the platform's AI rules explicitly forbid."""
    parsed = extract_json(raw_text)
    if not parsed:
        return None

    if not external_ai_allowed:
        provider_note = (
            "External AI is disabled for this organization's governance settings, so this is "
            "the heuristic fallback, not an AI-generated analysis."
        )
    else:
        provider_note = (
            "No AI provider was available or configured for this request, so this is the "
            "heuristic fallback, not an AI-generated analysis."
        )

    return AIResponseContract(
        what_happened=f"A {parsed.get('severity', incident.severity)}-severity incident was detected in "
                       f"{incident.service} ({incident.count} occurrence(s)).",
        why_it_happened=parsed.get("root_cause", ""),
        root_cause=parsed.get("root_cause", ""),
        evidence=[EvidenceItem(kind="log", reference=incident.id, excerpt=(incident.sample_raw or "")[:300])],
        confidence_score=int(parsed.get("confidence", 80)),
        reasoning_summary=(
            "This analysis was produced by matching the incident's sample log line against a "
            "library of known error signatures — it is deterministic pattern-matching, not "
            "AI reasoning over your specific system."
        ),
        assumptions=[
            "The matched error signature is representative of the true root cause.",
            provider_note,
        ],
        limitations=[
            "This analysis does not reason about your actual source code or infrastructure — "
            "it is based solely on recognizing a known error pattern.",
            "Confidence reflects pattern-match certainty, not verified root-cause certainty.",
        ],
        business_impact=parsed.get("business_impact", ""),
        technical_impact="",
        recommended_fix=parsed.get("fix", ""),
        alternative_fixes=[],
        code_suggestion=parsed.get("code_suggestion", ""),
        prevention_strategy=parsed.get("prevention", ""),
        related_incidents=[],
        related_documentation=[],
        estimated_fix_time=parsed.get("eta", ""),
        difficulty_level="moderate",
        source="heuristic",
        provider="heuristic",
    )
