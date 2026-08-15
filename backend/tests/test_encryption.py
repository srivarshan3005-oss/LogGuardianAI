from app.services.encryption import decrypt_secret, encrypt_secret


def test_encrypt_then_decrypt_roundtrips():
    plaintext = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz"
    ciphertext = encrypt_secret(plaintext)
    assert ciphertext != plaintext
    assert decrypt_secret(ciphertext) == plaintext


def test_ciphertext_does_not_contain_plaintext():
    plaintext = "sk-ant-super-secret-value-123456"
    ciphertext = encrypt_secret(plaintext)
    assert plaintext not in ciphertext


def test_decrypt_garbage_returns_none_not_raise():
    assert decrypt_secret("not-a-real-fernet-token") is None


def test_decrypt_wrong_key_returns_none(monkeypatch):
    plaintext = "sk-test-key-value"
    ciphertext = encrypt_secret(plaintext)

    monkeypatch.setattr("app.config.settings.ai_key_encryption_secret", "a-totally-different-secret")
    assert decrypt_secret(ciphertext) is None


def test_two_encryptions_of_same_plaintext_are_not_identical():
    """Fernet includes random IV/timestamp material — ciphertext must not be
    a deterministic function of plaintext alone (that would leak equality)."""
    plaintext = "sk-ant-same-key-both-times"
    assert encrypt_secret(plaintext) != encrypt_secret(plaintext)
