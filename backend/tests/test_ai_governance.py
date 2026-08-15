from app.ai.governance.classifier import classify
from app.ai.governance.consent import (
    get_org_ai_settings,
    resolve_allowed_providers,
    resolve_external_ai_allowed,
    has_consent,
)
from app.ai.governance.redactor import redact
from app.models import Organization


def test_redactor_detects_aws_key():
    text = "found AKIAIOSFODNN7EXAMPLE in the log"
    redacted, applied = redact(text)
    assert "aws_access_key" in applied
    assert "AKIAIOSFODNN7EXAMPLE" not in redacted


def test_redactor_detects_generic_api_key():
    text = 'config: api_key: "sk-1234567890abcdef1234"'
    redacted, applied = redact(text)
    assert "generic_api_key" in applied
    assert "sk-1234567890abcdef1234" not in redacted


def test_redactor_detects_password_field():
    text = "password: SuperSecret123"
    redacted, applied = redact(text)
    assert "password_field" in applied


def test_redactor_leaves_clean_text_unchanged():
    text = "OutOfMemoryError: heap space exceeded in order-service"
    redacted, applied = redact(text)
    assert applied == []
    assert redacted == text


def test_classifier_tags_secret_suspected():
    tags = classify("api_key: abc123")
    assert "secret_suspected" in tags


def test_classifier_tags_pii_suspected():
    tags = classify("user reported by test@example.com")
    assert "pii_suspected" in tags


def test_classifier_defaults_to_log():
    tags = classify("plain error message with no special content")
    assert tags == ["log"]


def test_consent_defaults_to_app_wide_setting(db_session):
    # No organization row at all -> falls back to app default (allowed).
    settings_dict = get_org_ai_settings(db_session, None)
    assert resolve_external_ai_allowed(settings_dict) is True
    assert resolve_allowed_providers(settings_dict) is None
    assert has_consent(settings_dict) is False


def test_consent_org_can_disable_external_ai(db_session):
    org = Organization(slug="gov-test-org", name="Gov Test Org",
                        ai_settings={"allow_external_ai": False})
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)

    settings_dict = get_org_ai_settings(db_session, org.id)
    assert resolve_external_ai_allowed(settings_dict) is False


def test_consent_org_can_restrict_providers(db_session):
    org = Organization(slug="gov-test-org-2", name="Gov Test Org 2",
                        ai_settings={"allowed_providers": ["openai"]})
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)

    settings_dict = get_org_ai_settings(db_session, org.id)
    assert resolve_allowed_providers(settings_dict) == ["openai"]
