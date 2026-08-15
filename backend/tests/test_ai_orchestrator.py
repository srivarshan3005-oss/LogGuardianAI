import pytest

from app.ai.providers.routing_policy import resolve_order


def test_resolve_order_default_includes_all_then_heuristic():
    order = resolve_order(allowed_providers=None, external_ai_allowed=True)
    assert order[-1] == "heuristic"
    assert "claude" in order
    assert "openai" in order
    assert "gemini" in order


def test_resolve_order_respects_allowlist():
    order = resolve_order(allowed_providers=["gemini"], external_ai_allowed=True)
    assert order == ["gemini", "heuristic"]


def test_resolve_order_empty_allowlist_falls_straight_to_heuristic():
    order = resolve_order(allowed_providers=[], external_ai_allowed=True)
    assert order == ["heuristic"]


def test_resolve_order_external_disabled_only_heuristic():
    order = resolve_order(allowed_providers=None, external_ai_allowed=False)
    assert order == ["heuristic"]


@pytest.mark.asyncio
async def test_orchestrator_falls_back_to_heuristic_with_no_keys_configured(db_session, test_org):
    """With zero provider API keys configured (the default test/dev state),
    every real analyze_incident call must still succeed via the heuristic
    fallback — this is the core 'app works with zero AI keys' guarantee."""
    from app.ai import orchestrator
    from app.models import Incident

    incident = Incident(
        organization_id=test_org.id, title="OutOfMemoryError", service="test-svc",
        module="JVM", severity="FATAL", count=4, score=90.0,
        sample_raw="OutOfMemoryError: heap space exceeded", status="open",
    )
    db_session.add(incident)
    db_session.commit()
    db_session.refresh(incident)

    result = await orchestrator.analyze_incident(db_session, incident, [], organization_id=test_org.id)
    assert result.source == "heuristic"
    assert result.provider == "heuristic"
    assert 0 <= result.confidence_score <= 100
    assert result.reasoning_summary  # never empty
    assert result.limitations  # heuristic path always discloses its limitations
