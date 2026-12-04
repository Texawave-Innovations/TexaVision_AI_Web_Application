"""Extended application settings for the SaaS platform.
Reads only from environment variables — no secrets in source code.
Extends the existing config.py Settings without replacing it.
"""
from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv
from pydantic import field_validator
from pydantic_settings import BaseSettings

from ..config import BACKEND_DIR

load_dotenv(BACKEND_DIR / ".env")


class SaaSSettings(BaseSettings):
    # PostgreSQL
    database_url: str = os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://texavision:texavision@localhost:5432/texavision"
    )
    database_url_sync: str = os.getenv(
        "DATABASE_URL_SYNC", "postgresql+psycopg2://texavision:texavision@localhost:5432/texavision"
    )

    # JWT
    secret_key: str = os.getenv("SECRET_KEY", "CHANGE_ME_BEFORE_PRODUCTION_USE_32_CHARS_MIN")
    algorithm: str = "HS256"
    access_token_expire_minutes: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
    refresh_token_expire_days: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))

    # Camera credential encryption (Fernet). Comma-separated; the FIRST key encrypts, all keys decrypt (rotation).
    # If unset, a key is derived from SECRET_KEY (works, but rotating SECRET_KEY then orphans stored camera passwords).
    credential_encryption_keys: str = os.getenv("CREDENTIAL_ENCRYPTION_KEY", "")

    # Valkey / Redis
    valkey_url: str = os.getenv("VALKEY_URL", "redis://localhost:6379/0")

    # App
    environment: str = os.getenv("ENVIRONMENT", "development")
    debug: bool = os.getenv("DEBUG", "0") == "1"

    # Email (SMTP — free, no paid service)
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_from: str = os.getenv("SMTP_FROM", "")
    # Legacy .env names already present in this deployment; used as the SMTP login when SMTP_USER/SMTP_PASSWORD are unset.
    sender_email: str = os.getenv("SENDER_EMAIL", "")
    sender_password: str = os.getenv("SENDER_PASSWORD", "")
    smtp_security: str = os.getenv("SMTP_SECURITY", "starttls")   # starttls | ssl | none

    # Account security
    allow_registration: bool = os.getenv("ALLOW_REGISTRATION", "1").strip().lower() not in ("0", "false", "no", "off")
    register_max_per_hour: int = int(os.getenv("REGISTER_MAX_PER_HOUR", "5"))        # per client IP
    app_base_url: str = os.getenv("APP_BASE_URL", "").rstrip("/")                      # used in password-reset e-mail links
    password_reset_minutes: int = int(os.getenv("PASSWORD_RESET_MINUTES", "30"))

    # Secure video playback (MediaMTX calls /api/v1/media/auth for every publish/read)
    media_token_seconds: int = int(os.getenv("MEDIA_TOKEN_SECONDS", "60"))
    # Networks whose RTSP publish/read needs no token (the backend's own ffmpeg publishers and detector). Default: this machine only.
    media_internal_cidrs: str = os.getenv("MEDIA_INTERNAL_CIDRS", "127.0.0.0/8,::1/128")

    @field_validator("secret_key")
    @classmethod
    def _check_secret(cls, v: str) -> str:
        if v == "CHANGE_ME_BEFORE_PRODUCTION_USE_32_CHARS_MIN" and os.getenv("ENVIRONMENT") == "production":
            raise ValueError("SECRET_KEY must be set in production")
        return v

    model_config = {"env_file": str(BACKEND_DIR / ".env"), "extra": "ignore"}


@lru_cache
def get_saas_settings() -> SaaSSettings:
    return SaaSSettings()
