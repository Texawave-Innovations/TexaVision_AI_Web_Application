"""Camera credential vault: reversible encryption (Fernet = AES-128-CBC + HMAC-SHA256, free `cryptography` lib).

Camera passwords must be *sent* to the camera, so a one-way hash cannot work. Plaintext is never stored, logged or
returned by an API; it exists in memory only while a connection is being made.
Keys: CREDENTIAL_ENCRYPTION_KEY (comma-separated Fernet keys; first encrypts, all decrypt -> rotation).
Fallback: a key derived (HKDF-SHA256) from SECRET_KEY.
"""
from __future__ import annotations

import base64

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .settings import get_saas_settings


class VaultError(Exception):
    """Stored credential cannot be decrypted (key changed/rotated away). Message never contains secrets."""


def generate_key() -> str:
    return Fernet.generate_key().decode()


def _derived_key(secret: str) -> bytes:
    raw = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"texavision-camera-vault-v1",
               info=b"camera-credentials").derive(secret.encode())
    return base64.urlsafe_b64encode(raw)


def _fernet(keys: str | None = None, secret: str | None = None) -> MultiFernet:
    s = get_saas_settings()
    keys = s.credential_encryption_keys if keys is None else keys
    ks = [k.strip().encode() for k in keys.split(",") if k.strip()]
    if not ks:
        ks = [_derived_key(secret if secret is not None else s.secret_key)]
    return MultiFernet([Fernet(k) for k in ks])


def encrypt_secret(plaintext: str, *, keys: str | None = None, secret: str | None = None) -> str:
    return _fernet(keys, secret).encrypt(plaintext.encode()).decode()


def decrypt_secret(token: str, *, keys: str | None = None, secret: str | None = None) -> str:
    try:
        return _fernet(keys, secret).decrypt(token.encode()).decode()
    except (InvalidToken, ValueError) as e:
        raise VaultError("Stored camera credential cannot be decrypted with the configured key(s)") from e


def rotate(token: str, *, keys: str | None = None, secret: str | None = None) -> str:
    """Re-encrypt with the primary key (use after adding a new first key)."""
    return _fernet(keys, secret).rotate(token.encode()).decode()
