import pytest

from app.core import vault


def test_roundtrip_and_ciphertext_hides_plaintext():
    tok = vault.encrypt_secret("s3cret-Pa$$", keys=vault.generate_key())
    assert "s3cret" not in tok


def test_decrypt_with_same_key():
    k = vault.generate_key()
    tok = vault.encrypt_secret("hunter2", keys=k)
    assert vault.decrypt_secret(tok, keys=k) == "hunter2"


def test_wrong_key_raises_without_leaking():
    tok = vault.encrypt_secret("hunter2", keys=vault.generate_key())
    with pytest.raises(vault.VaultError) as e:
        vault.decrypt_secret(tok, keys=vault.generate_key())
    assert "hunter2" not in str(e.value)


def test_key_rotation_old_ciphertext_still_readable_and_rotatable():
    old, new = vault.generate_key(), vault.generate_key()
    tok = vault.encrypt_secret("pw", keys=old)
    keys = f"{new},{old}"                       # new primary, old still accepted
    assert vault.decrypt_secret(tok, keys=keys) == "pw"
    rotated = vault.rotate(tok, keys=keys)
    assert vault.decrypt_secret(rotated, keys=new) == "pw"   # now readable with only the new key


def test_derived_key_fallback_is_deterministic_per_secret():
    tok = vault.encrypt_secret("pw", keys="", secret="A" * 40)
    assert vault.decrypt_secret(tok, keys="", secret="A" * 40) == "pw"
    with pytest.raises(vault.VaultError):
        vault.decrypt_secret(tok, keys="", secret="B" * 40)


def test_each_encryption_is_unique():
    k = vault.generate_key()
    assert vault.encrypt_secret("pw", keys=k) != vault.encrypt_secret("pw", keys=k)
