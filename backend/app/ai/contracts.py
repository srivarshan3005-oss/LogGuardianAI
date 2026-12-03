"""
The single, standardized response shape every AI-touching feature in
LogGuardian returns, regardless of which provider (Claude / OpenAI / Gemini /
heuristic) actually answered. See docs/ARCHITECTURE_AI_LAYER.md.

This is Phase 1's foundational deliverable: before this contract existed,
each of the three AI call sites (incident analysis, chat, comms) shaped its
own ad hoc response. Every feature going forward — including every later
phase's agents — returns this same shape.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class EvidenceItem(BaseModel):
    """One citation backing a claim in the response — a concrete source,
    not a vague reference."""
    kind: Literal["log", "incident", "knowledge_base", "prior_analysis", "user_input", "other"] = "other"
    reference: str = ""     # e.g. an incident ID, log entry ID, KB entry ID
    excerpt: str = ""       # short supporting excerpt, not a full reproduction


class AIResponseContract(BaseModel):
    """
    Required by the blueprint's AI Rules: every response must be able to show
    what happened, why, root cause, evidence, confidence, its own reasoning,
    what it assumed vs. knows, its limitations, business/technical impact,
    fix options, prevention, related context, effort estimate, and which
    provider produced it — so no field here is optional/cosmetic.
    """
    # --- What happened / why / root cause ---
    what_happened: str
    why_it_happened: str
    root_cause: str

    # --- Evidence & confidence (never invent facts; distinguish fact from assumption) ---
    evidence: list[EvidenceItem] = Field(default_factory=list)
    confidence_score: int = Field(ge=0, le=100)
    reasoning_summary: str = Field(
        description="A visible, human-readable summary of how the AI reached this "
                    "conclusion — not hidden chain-of-thought, a plain explanation."
    )
    assumptions: list[str] = Field(
        default_factory=list,
        description="Claims in this response that are inferred/assumed rather than "
                    "directly evidenced — kept separate from confirmed facts.",
    )
    limitations: list[str] = Field(
        default_factory=list,
        description="What this analysis could NOT determine or verify, stated plainly.",
    )

    # --- Impact ---
    business_impact: str
    technical_impact: str

    # --- Fixes ---
    recommended_fix: str
    alternative_fixes: list[str] = Field(default_factory=list)
    code_suggestion: str = ""
    prevention_strategy: str

    # --- Related context ---
    related_incidents: list[str] = Field(default_factory=list)
    related_documentation: list[str] = Field(default_factory=list)

    # --- Effort ---
    estimated_fix_time: str = ""
    difficulty_level: Literal["trivial", "easy", "moderate", "hard", "expert"] = "moderate"

    # --- Provenance (Provider Abstraction Layer requirement: always disclosed) ---
    source: Literal["ai", "heuristic"] = "heuristic"
    provider: str = "heuristic"
    generated_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = ConfigDict(
        json_schema_extra={
            "description": "Standardized AI response contract used by every "
                            "AI-touching feature in LogGuardian (Phase 1)."
        }
    )


class AIRequestContext(BaseModel):
    """
    Structured context passed alongside a prompt. LLM-backed providers mostly
    ignore this and just use system/prompt text; the heuristic provider and
    any future local-model provider use it directly instead of trying to
    parse meaning back out of free text, which would be worse engineering.
    """
    task: Literal["analyze_incident", "runbook", "chat", "comms", "repository_assistant"]
    incident_id: str | None = None
    extra: dict = Field(default_factory=dict)
