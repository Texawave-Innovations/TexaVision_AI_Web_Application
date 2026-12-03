"""Password hashing (Argon2) and JWT token utilities.
Passwords are NEVER stored in plaintext. Camera credentials stay in .env — never here.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from .settings import get_saas_settings

_settings = get_saas_settings()
_ph = PasswordHasher()


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------

def hash_password(plain: str) -> str:
    return _ph.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, plain)
    except VerifyMismatchError:
        return False


def password_needs_rehash(hashed: str) -> bool:
    return _ph.check_needs_rehash(hashed)


# ---------------------------------------------------------------------------
# JWT
# ---------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_token(subject: str, extra: dict[str, Any] | None = None) -> str:
    payload = {
        "sub": subject,
        "type": "access",
        "iat": _now(),
        "exp": _now() + timedelta(minutes=_settings.access_token_expire_minutes),
        **(extra or {}),
    }
    return jwt.encode(payload, _settings.secret_key, algorithm=_settings.algorithm)


def create_refresh_token(subject: str, jti: str | None = None) -> str:
    payload = {
        "sub": subject,
        "type": "refresh",
        "jti": jti or uuid.uuid4().hex,
        "iat": _now(),
        "exp": _now() + timedelta(days=_settings.refresh_token_expire_days),
    }
    return jwt.encode(payload, _settings.secret_key, algorithm=_settings.algorithm)


def decode_token(token: str) -> dict[str, Any]:
    """Raises jwt.InvalidTokenError on invalid/expired tokens."""
    return jwt.decode(token, _settings.secret_key, algorithms=[_settings.algorithm])
