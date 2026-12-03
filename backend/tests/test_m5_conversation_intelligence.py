from types import SimpleNamespace

from app.services.conversation_intelligence import summarize_messages, _contains_secret


def test_summary_preserves_speaker_provenance_and_explicit_requirements():
    messages = [
        SimpleNamespace(id="m1", role="user", content="You must preserve src/main.py and never expose API_KEY=abc123."),
        SimpleNamespace(id="m2", role="assistant", content="I suggest splitting the service into two modules."),
    ]
    result = summarize_messages(messages)
    assert "User-provided statements" in result
    assert "USER (message m1)" in result
    assert "must preserve src/main.py" in result
    assert "[REDACTED SECRET]" in result
    assert "Assistant suggestions" in result
    assert "ASSISTANT (message m2)" in result
    assert "Current user instructions take precedence" in result


def test_memory_secret_detector_rejects_credentials():
    assert _contains_secret("password: super-secret")
    assert _contains_secret("ghp_abcdefghijklmnopqrstuvwxyz123456")
    assert _contains_secret("sk-proj-abcdefghijklmnopqrstuvwxyz123456")
    assert not _contains_secret("Prefer compact tables for project reports")
