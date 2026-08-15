import uuid

import pytest

from app.models import User, UserAISetting
from app.services import user_ai_settings


def _make_user(db_session, test_org):
    username = f"aikeyuser{uuid.uuid4().hex[:8]}"
    user = User(
        organization_id=test_org.id, username=username, email=f"{username}@example.com",
        password_hash="not-a-real-hash",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def test_get_status_when_none_configured(db_session, test_org):
    user = _make_user(db_session, test_org)
    status = user_ai_settings.get_status(db_session, user.id)
    assert status == {"configured": False, "provider": None, "masked_key": None}


def test_save_key_then_status_never_exposes_full_key(db_session, test_org):
    user = _make_user(db_session, test_org)
    real_key = "sk-ant-api03-verysecretvalue1234567890"

    status = user_ai_settings.save_key(db_session, user.id, "claude", real_key)
    assert status["configured"] is True
    assert status["provider"] == "claude"
    assert status["masked_key"] != real_key
    assert real_key not in status["masked_key"]
    assert status["masked_key"].count("*") > 0

    # Re-reading status independently must also never leak the full key.
    status2 = user_ai_settings.get_status(db_session, user.id)
    assert status2["masked_key"] != real_key
    assert real_key not in str(status2)


def test_key_is_encrypted_at_rest(db_session, test_org):
    user = _make_user(db_session, test_org)
    real_key = "sk-ant-api03-plaintextshouldneverappear"
    user_ai_settings.save_key(db_session, user.id, "claude", real_key)

    row = db_session.query(UserAISetting).filter(UserAISetting.user_id == user.id).first()
    assert row is not None
    assert row.encrypted_api_key != real_key
    assert real_key not in row.encrypted_api_key


def test_save_key_upserts_existing_row(db_session, test_org):
    user = _make_user(db_session, test_org)
    user_ai_settings.save_key(db_session, user.id, "claude", "sk-ant-first-key-value-000000")
    user_ai_settings.save_key(db_session, user.id, "openai", "sk-openai-second-key-111111")

    rows = db_session.query(UserAISetting).filter(UserAISetting.user_id == user.id).all()
    assert len(rows) == 1  # upsert, not a second row
    assert rows[0].provider == "openai"

    provider, key = user_ai_settings.get_decrypted_key(db_session, user.id)
    assert provider == "openai"
    assert key == "sk-openai-second-key-111111"


def test_delete_key_removes_row(db_session, test_org):
    user = _make_user(db_session, test_org)
    user_ai_settings.save_key(db_session, user.id, "claude", "sk-ant-to-be-deleted-000000")
    assert user_ai_settings.get_status(db_session, user.id)["configured"] is True

    deleted = user_ai_settings.delete_key(db_session, user.id)
    assert deleted is True
    assert user_ai_settings.get_status(db_session, user.id) == {
        "configured": False, "provider": None, "masked_key": None,
    }


def test_delete_key_when_nothing_configured_is_a_noop(db_session, test_org):
    user = _make_user(db_session, test_org)
    assert user_ai_settings.delete_key(db_session, user.id) is False


def test_invalid_provider_rejected(db_session, test_org):
    user = _make_user(db_session, test_org)
    with pytest.raises(ValueError):
        user_ai_settings.save_key(db_session, user.id, "not-a-real-provider", "sk-ant-abcdefgh12345")


def test_empty_key_rejected(db_session, test_org):
    user = _make_user(db_session, test_org)
    with pytest.raises(ValueError):
        user_ai_settings.save_key(db_session, user.id, "claude", "")


def test_too_short_key_rejected(db_session, test_org):
    user = _make_user(db_session, test_org)
    with pytest.raises(ValueError):
        user_ai_settings.save_key(db_session, user.id, "claude", "short")


def test_get_decrypted_key_returns_none_when_unconfigured(db_session, test_org):
    user = _make_user(db_session, test_org)
    assert user_ai_settings.get_decrypted_key(db_session, user.id) is None


def test_get_decrypted_key_returns_none_for_missing_user_id(db_session):
    assert user_ai_settings.get_decrypted_key(db_session, None) is None


def test_user_a_key_is_independent_of_user_b(db_session, test_org):
    """Not an IDOR test (that's enforced at the router layer via the
    authenticated user's own id) — this just verifies the service performs
    genuinely per-user storage/retrieval with no cross-contamination."""
    user_a = _make_user(db_session, test_org)
    user_b = _make_user(db_session, test_org)

    user_ai_settings.save_key(db_session, user_a.id, "claude", "sk-ant-user-a-key-000000")
    user_ai_settings.save_key(db_session, user_b.id, "openai", "sk-openai-user-b-key-111111")

    a_provider, a_key = user_ai_settings.get_decrypted_key(db_session, user_a.id)
    b_provider, b_key = user_ai_settings.get_decrypted_key(db_session, user_b.id)

    assert a_provider == "claude" and a_key == "sk-ant-user-a-key-000000"
    assert b_provider == "openai" and b_key == "sk-openai-user-b-key-111111"
    assert a_key != b_key


def test_deleting_user_cascades_to_ai_setting(db_session, test_org):
    user = _make_user(db_session, test_org)
    user_ai_settings.save_key(db_session, user.id, "claude", "sk-ant-cascade-test-000000")

    db_session.delete(user)
    db_session.commit()

    remaining = db_session.query(UserAISetting).filter(UserAISetting.user_id == user.id).first()
    assert remaining is None
