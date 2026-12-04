"""Startup configuration validation (Phase 9). Reports problems WITHOUT ever printing a secret value.

  python -m app.core.envcheck        # exit 1 when there is an error (use in deployment pipelines)

In ENVIRONMENT=production an error aborts startup; in development the same findings are logged as warnings.
"""
from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass

from pydantic import ValidationError

from .settings import SaaSSettings, get_saas_settings

DEFAULT_SECRET = "CHANGE_ME_BEFORE_PRODUCTION_USE_32_CHARS_MIN"
log = logging.getLogger("app.config")


@dataclass(frozen=True)
class Finding:
    level: str          # "error" | "warning" | "info"
    key: str
    message: str


def _load() -> SaaSSettings:
    """Settings, or RuntimeError describing which fields are invalid (field names and messages only - never the values)."""
    try:
        return get_saas_settings()
    except ValidationError as e:
        raise RuntimeError("Invalid configuration: " + "; ".join(
            f"{'.'.join(str(p) for p in x['loc'])}: {x['msg'].removeprefix('Value error, ')}" for x in e.errors()))


def check(s: SaaSSettings | None = None) -> list[Finding]:
    s = s or _load()
    prod = s.environment.lower() == "production"
    out: list[Finding] = []

    def add(level: str, key: str, msg: str):
        out.append(Finding(level, key, msg))

    if s.secret_key == DEFAULT_SECRET:
        add("error" if prod else "warning", "SECRET_KEY", "Using the built-in default signing key. Set a long random SECRET_KEY.")
    elif len(s.secret_key) < 32:
        add("error" if prod else "warning", "SECRET_KEY", "SECRET_KEY is shorter than 32 characters.")
    if not s.credential_encryption_keys:
        add("error" if prod else "warning", "CREDENTIAL_ENCRYPTION_KEY",
            "Not set: camera passwords are encrypted with a key derived from SECRET_KEY, so rotating SECRET_KEY would orphan them.")
    url = s.database_url
    if "texavision:texavision@" in url:
        add("error" if prod else "warning", "DATABASE_URL", "The database URL uses the default texavision/texavision credentials.")
    if not url.startswith("postgresql"):
        add("error", "DATABASE_URL", "DATABASE_URL must be a PostgreSQL URL (postgresql+asyncpg://...).")
    if prod and s.debug:
        add("error", "DEBUG", "DEBUG must be off in production.")
    if s.smtp_host or s.smtp_user or s.sender_email:
        if not (s.smtp_password or s.sender_password):
            add("warning", "SMTP_PASSWORD", "An SMTP user/sender is configured but no password is set; e-mail will fail.")
        add("info", "SMTP", "E-mail delivery is configured.")
    else:
        add("info", "SMTP", "E-mail delivery is not configured; only in-app notifications will be created.")
    if (s.smtp_host or s.smtp_user or s.sender_email) and not s.app_base_url:
        add("error" if prod else "info", "APP_BASE_URL", "Not set: password-reset e-mails need the public URL of the app (e.g. https://cctv.example.com).")
    if prod and not os.getenv("ALLOWED_HOSTS"):
        add("info", "ALLOWED_HOSTS", "Consider running behind a TLS-terminating reverse proxy (see docs/DEPLOYMENT.md).")
    return out


def enforce(s: SaaSSettings | None = None) -> list[Finding]:
    """Log findings; raise RuntimeError on errors in production. Returns the findings."""
    s = s or _load()
    findings = check(s)
    for f in findings:
        {"error": log.error, "warning": log.warning}.get(f.level, log.info)("config %s: %s", f.key, f.message)
    errors = [f for f in findings if f.level == "error"]
    if errors and s.environment.lower() == "production":
        raise RuntimeError("Refusing to start: " + "; ".join(f"{f.key}: {f.message}" for f in errors))
    return findings


if __name__ == "__main__":  # pragma: no cover
    try:
        fs = check()
    except RuntimeError as e:
        print(f"[ERROR  ] {e}")
        sys.exit(1)
    for f in fs:
        print(f"[{f.level.upper():7}] {f.key}: {f.message}")
    sys.exit(1 if any(f.level == "error" for f in fs) else 0)
