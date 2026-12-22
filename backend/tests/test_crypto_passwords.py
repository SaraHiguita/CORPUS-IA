import pytest

from app.core.crypto import DecryptionError, decrypt_field, encrypt_field
from app.core.security import (generate_temporary_password, hash_password, password_policy_errors,
                               verify_password)


def test_argon2id_hash_and_verify():
    h = hash_password("Una-Clave-Larga-2026")
    assert h.startswith("$argon2id$")
    assert "Una-Clave-Larga-2026" not in h
    assert verify_password(h, "Una-Clave-Larga-2026")
    assert not verify_password(h, "una-clave-larga-2026")
    assert not verify_password(None, "cualquier-cosa")


def test_same_password_different_hashes():
    assert hash_password("Repetida-Clave-99") != hash_password("Repetida-Clave-99")


@pytest.mark.parametrize("pw", ["corta1!A", "solominusculaslarga", "password123", "ana.perez-2026X"])
def test_policy_rejects_weak(pw):
    assert password_policy_errors(pw, email="ana.perez@empresa.co", full_name="Ana Pérez")


def test_policy_accepts_strong_and_temp_passwords():
    assert password_policy_errors("Tejado-Verde-Lluvia-42") == []
    for _ in range(20):
        assert password_policy_errors(generate_temporary_password()) == []


def test_field_encryption_roundtrip_and_binding():
    enc = encrypt_field("JBSWY3DPEHPK3PXP", "user:1:mfa")
    assert enc.startswith("v1:k1:") and "JBSWY3DPEHPK3PXP" not in enc
    assert decrypt_field(enc, "user:1:mfa") == "JBSWY3DPEHPK3PXP"
    with pytest.raises(DecryptionError):
        decrypt_field(enc, "user:2:mfa")            # copied to another user
    tampered = enc[:-4] + ("AAAA" if not enc.endswith("AAAA") else "BBBB")
    with pytest.raises(DecryptionError):
        decrypt_field(tampered, "user:1:mfa")       # modified ciphertext
