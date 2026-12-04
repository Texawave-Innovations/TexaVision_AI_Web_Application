"""E-mail outbox dispatcher (Phase 6C).

Producers insert EMAIL notifications with status PENDING and next_attempt_at; this loop claims due rows, sends them via
SMTP (in a thread), and records SENT / retry-with-backoff / FAILED. A claim pushes next_attempt_at forward (a lease) so a
crashed worker's rows are retried later and two workers never send the same row at once (SKIP LOCKED on PostgreSQL).
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..models.auth import User
from ..models.notifications import Notification, NotificationChannel, NotificationStatus
from .mailer import SmtpConfig, load_config, redact, send_email

log = logging.getLogger("notifications.dispatch")

MAX_ATTEMPTS = 5
BACKOFF_SECONDS = (60, 300, 1800, 7200)          # after attempt 1,2,3,4
LEASE_SECONDS = 300
BATCH = 20

Sender = Callable[[SmtpConfig, str, str, str], None]


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def process_due(factory: async_sessionmaker[AsyncSession], cfg: SmtpConfig | None, sender: Sender = send_email,
                      now: datetime | None = None) -> dict[str, int]:
    """One dispatch pass. Returns counters {sent, retried, failed}."""
    out = {"sent": 0, "retried": 0, "failed": 0}
    if cfg is None:
        return out
    now = now or _now()
    async with factory() as db:                                   # claim
        stmt = (select(Notification.id).where(
            Notification.channel == NotificationChannel.EMAIL, Notification.status == NotificationStatus.PENDING,
            (Notification.next_attempt_at.is_(None)) | (Notification.next_attempt_at <= now))
            .order_by(Notification.created_at).limit(BATCH))
        if db.get_bind().dialect.name == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)
        ids = list((await db.execute(stmt)).scalars())
        if not ids:
            return out
        rows = (await db.execute(select(Notification).where(Notification.id.in_(ids)))).scalars().all()
        for n in rows:
            n.next_attempt_at = now + timedelta(seconds=LEASE_SECONDS)
        await db.commit()
    for nid in ids:
        async with factory() as db:
            n = await db.get(Notification, nid)
            if n is None or n.status != NotificationStatus.PENDING:
                continue
            addr = (await db.execute(select(User.email).where(User.id == n.user_id, User.is_active.is_(True)))).scalar_one_or_none()
            n.attempts += 1
            err = None
            if addr is None:
                err = "Recipient is missing or inactive"
                n.attempts = MAX_ATTEMPTS                         # not retryable
            else:
                try:
                    await asyncio.to_thread(sender, cfg, addr, n.subject or "TexaVision notification", n.body)
                except Exception as e:                            # noqa: BLE001 - record any delivery failure
                    err = redact(f"{type(e).__name__}: {e}", cfg)
            if err is None:
                n.status, n.sent_at, n.error, n.next_attempt_at = NotificationStatus.SENT, _now(), None, None
                out["sent"] += 1
            elif n.attempts >= MAX_ATTEMPTS:
                n.status, n.error, n.next_attempt_at = NotificationStatus.FAILED, err, None
                out["failed"] += 1
            else:
                delay = BACKOFF_SECONDS[min(n.attempts - 1, len(BACKOFF_SECONDS) - 1)]
                n.error, n.next_attempt_at = err, _now() + timedelta(seconds=delay)
                out["retried"] += 1
            await db.commit()
    return out


class Dispatcher:
    def __init__(self, factory: async_sessionmaker[AsyncSession], interval: float = 15.0):
        self.factory, self.interval = factory, interval
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="notification-dispatcher")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        while True:
            try:
                await process_due(self.factory, load_config())
            except asyncio.CancelledError:
                raise
            except Exception:                                      # pragma: no cover - never let the loop die
                log.exception("dispatch pass failed")
            await asyncio.sleep(self.interval)
