import jwt
import pytest

from app.core.security import (create_access_token, create_refresh_token, decode_token, hash_password,
                               verify_password)


def test_password_hash_is_argon2_and_verifies():
    h = hash_password("S3cure-passw0rd")
    assert h.startswith("$argon2") and "S3cure" not in h
    assert verify_password("S3cure-passw0rd", h)
    assert not verify_password("wrong", h)


def test_tokens_roundtrip_and_types():
    assert decode_token(create_access_token("u1"))["type"] == "access"
    assert decode_token(create_refresh_token("u1"))["type"] == "refresh"
    with pytest.raises(jwt.InvalidTokenError):
        decode_token("not.a.token")
