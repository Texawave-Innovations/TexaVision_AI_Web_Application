"""Account e-mails that are sent immediately (password reset). Uses the same verified SMTP configuration as notifications.
Never raises into the request: failures are logged with credentials redacted."""
from __future__ import annotations

import logging

from . import mailer

log = logging.getLogger("notifications.account")


def send_plain(to_addr: str, subject: str, body: str) -> bool:
    cfg = mailer.load_config()
    if cfg is None:
        log.warning("account e-mail not sent: SMTP is not configured")
        return False
    try:
        mailer.send_email(cfg, to_addr, subject, body)
        log.info("account e-mail accepted by the SMTP server")
        return True
    except Exception as e:                                             # noqa: BLE001 - recorded, never propagated
        log.error("account e-mail failed: %s", mailer.redact(f"{type(e).__name__}: {e}", cfg))
        return False
