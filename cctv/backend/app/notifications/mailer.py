"""SMTP delivery (Phase 6C). Standard library only; blocking smtplib calls are run in a worker thread by the dispatcher.

Configuration comes from the existing .env: SMTP_HOST/SMTP_PORT/SMTP_USER/SMTP_PASSWORD/SMTP_FROM when present, otherwise
the legacy SENDER_EMAIL/SENDER_PASSWORD pair (host defaults to smtp.gmail.com:587 STARTTLS for a gmail.com sender).
Nothing here ever logs or returns the password; error text is redacted before it is stored.
"""
from __future__ import annotations

import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr

from ..core.settings import get_saas_settings

_CRLF = re.compile(r"[\r\n]+")


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    sender: str
    security: str = "starttls"       # starttls | ssl | none
    timeout: float = 20.0

    def __repr__(self) -> str:       # never leak the password through logging/debugging
        return f"SmtpConfig(host={self.host!r}, port={self.port}, security={self.security!r})"


def load_config() -> SmtpConfig | None:
    """The configured SMTP settings, or None when e-mail delivery is not configured."""
    s = get_saas_settings()
    user = s.smtp_user or s.sender_email
    password = s.smtp_password or s.sender_password
    host = s.smtp_host
    if not host and user.lower().endswith(("@gmail.com", "@googlemail.com")):
        host = "smtp.gmail.com"
    if not host:
        return None
    sender = s.smtp_from or s.sender_email or user
    if not sender:
        return None
    return SmtpConfig(host=host, port=s.smtp_port, user=user, password=password, sender=sender,
                      security=(s.smtp_security or "starttls").lower())


def redact(text: str, cfg: SmtpConfig | None) -> str:
    """Strip secrets from an error message before it is persisted or shown."""
    out = text or ""
    if cfg is not None:
        for secret in (cfg.password, cfg.user):
            if secret:
                out = out.replace(secret, "***")
    return out[:500]


def send_email(cfg: SmtpConfig, to_addr: str, subject: str, body: str) -> None:
    """Send one plain-text message. Raises on any failure (the caller records it)."""
    msg = EmailMessage()
    msg["From"] = formataddr(("TexaVision AI", cfg.sender))
    msg["To"] = _CRLF.sub("", to_addr)                       # header-injection guard
    msg["Subject"] = _CRLF.sub(" ", subject)[:200]
    msg.set_content(body)
    ctx = ssl.create_default_context()
    if cfg.security == "ssl":
        server = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=cfg.timeout, context=ctx)
    else:
        server = smtplib.SMTP(cfg.host, cfg.port, timeout=cfg.timeout)
    with server:
        if cfg.security == "starttls":
            server.starttls(context=ctx)
        if cfg.user and cfg.password and cfg.security != "none":
            server.login(cfg.user, cfg.password)
        server.send_message(msg)
