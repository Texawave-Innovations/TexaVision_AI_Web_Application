"""Phase 6C: e-mail outbox, dispatcher (retry/backoff/failure/redaction) and real smtplib delivery to a LOCAL sink.
No test here ever contacts a real mail server."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

import app.notifications.mailer as mailer
from app.models import Notification
from app.models.notifications import NotificationChannel, NotificationStatus
from app.notifications.dispatcher import BACKOFF_SECONDS, MAX_ATTEMPTS, process_due
from app.notifications.mailer import SmtpConfig, redact, send_email
from app.occupancy.notifier import notify_vacancy

from .test_notifications_api import T0, tenant_with_people, uid, vacate  # noqa: F401
from .test_phase3_api import PW, env, register  # noqa: F401

CFG = SmtpConfig(host="127.0.0.1", port=1, user="sender@example.com", password="s3cretpass", sender="sender@example.com", security="none")


async def opt_in_email(c, maker, email="mgr@acme.io"):
    h = {"Authorization": "Bearer " + (await c.post("/api/v1/auth/login", json={"email": email, "password": PW})).json()["access_token"]}
    r = await c.put("/api/v1/notifications/preferences", headers=h, json={"items": [{"event_type": "seat_vacant", "in_app": True, "email": True}]})
    assert r.status_code == 200


async def email_rows(maker):
    async with maker() as s:
        return (await s.execute(select(Notification).where(Notification.channel == NotificationChannel.EMAIL))).scalars().all()


async def test_email_queued_only_for_opted_in_users_and_only_when_configured(env, monkeypatch):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    await opt_in_email(c, maker)
    await vacate(maker, org)                                          # SMTP not configured (autouse fixture): no e-mail rows
    assert await email_rows(maker) == []
    monkeypatch.setattr(mailer, "load_config", lambda: CFG)
    await vacate(maker, org)
    rows = await email_rows(maker)
    assert len(rows) == 1 and rows[0].user_id == await uid(maker, "mgr@acme.io")        # only the opted-in manager, not the admin
    r = rows[0]
    assert r.status == NotificationStatus.PENDING and r.attempts == 0 and r.next_attempt_at is not None and r.sent_at is None


async def test_dispatch_sends_marks_sent_and_is_idempotent(env, monkeypatch):
    c, maker = env
    _, org = await tenant_with_people(c, maker)
    await opt_in_email(c, maker)
    monkeypatch.setattr(mailer, "load_config", lambda: CFG)
    await vacate(maker, org)
    sent = []
    out = await process_due(maker, CFG, lambda cfg, to, subj, body: sent.append((to, subj)))
    assert out == {"sent": 1, "retried": 0, "failed": 0} and sent == [("mgr@acme.io", "Seat vacant: A1")]
    r = (await email_rows(maker))[0]
    assert r.status == NotificationStatus.SENT and r.sent_at is not None and r.error is None and r.attempts == 1
    assert (await process_due(maker, CFG, lambda *a: sent.append(a)))["sent"] == 0 and len(sent) == 1      # never sent twice


async def test_dispatch_retries_with_backoff_then_fails_with_redacted_error(env, monkeypatch):
    c, maker = env
    _, org = await tenant_with_people(c, maker)
    await opt_in_email(c, maker)
    monkeypatch.setattr(mailer, "load_config", lambda: CFG)
    await vacate(maker, org)

    def boom(cfg, to, subj, body):
        raise RuntimeError(f"login failed for {cfg.user} password {cfg.password}")

    now = datetime.now(timezone.utc)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        out = await process_due(maker, CFG, boom, now=now)
        r = (await email_rows(maker))[0]
        assert r.attempts == attempt
        if attempt < MAX_ATTEMPTS:
            assert out["retried"] == 1 and r.status == NotificationStatus.PENDING
            nxt = r.next_attempt_at.replace(tzinfo=timezone.utc)
            assert nxt > now                                           # backed off into the future
            assert (await process_due(maker, CFG, boom, now=now))["retried"] == 0          # not due yet: not retried early
            now = nxt + timedelta(seconds=1)
    assert out["failed"] == 1 and r.status == NotificationStatus.FAILED and r.next_attempt_at is None
    assert "s3cretpass" not in r.error and "sender@example.com" not in r.error and "***" in r.error
    assert BACKOFF_SECONDS[0] < BACKOFF_SECONDS[1] < BACKOFF_SECONDS[2]


async def test_inactive_recipient_fails_without_retry_and_unconfigured_does_nothing(env, monkeypatch):
    c, maker = env
    _, org = await tenant_with_people(c, maker)
    await opt_in_email(c, maker)
    monkeypatch.setattr(mailer, "load_config", lambda: CFG)
    await vacate(maker, org)
    assert (await process_due(maker, None, lambda *a: None)) == {"sent": 0, "retried": 0, "failed": 0}
    async with maker() as s:
        from app.models import User
        u = (await s.execute(select(User).where(User.email == "mgr@acme.io"))).scalar_one()
        u.is_active = False
        await s.commit()
    out = await process_due(maker, CFG, lambda *a: pytest.fail("must not send to an inactive user"))
    assert out["failed"] == 1 and (await email_rows(maker))[0].status == NotificationStatus.FAILED


def test_redact_and_config_repr_never_leak():
    assert "s3cretpass" not in repr(CFG) and "sender@example.com" not in redact("x sender@example.com s3cretpass y", CFG)


def test_load_config_defaults_for_gmail_sender(monkeypatch):
    import app.core.settings as st
    monkeypatch.undo()                                                # real load_config (autouse patch removed)
    s = st.SaaSSettings(smtp_host="", smtp_user="", smtp_password="", smtp_from="", sender_email="me@gmail.com", sender_password="pw")
    monkeypatch.setattr(mailer, "get_saas_settings", lambda: s)
    cfg = mailer.load_config()
    assert (cfg.host, cfg.port, cfg.security, cfg.sender, cfg.user) == ("smtp.gmail.com", 587, "starttls", "me@gmail.com", "me@gmail.com")
    monkeypatch.setattr(mailer, "get_saas_settings", lambda: st.SaaSSettings(smtp_host="", smtp_user="", smtp_password="", smtp_from="", sender_email="", sender_password=""))
    assert mailer.load_config() is None


async def test_real_smtplib_delivery_to_local_sink():
    """Exercise the actual smtplib code path against an in-process SMTP server (no network beyond loopback)."""
    received = []

    async def handle(reader, writer):
        async def say(x):
            writer.write(x.encode() + b"\r\n")
            await writer.drain()
        await say("220 sink ready")
        data_mode, buf = False, []
        while line := await reader.readline():
            t = line.decode(errors="replace").rstrip("\r\n")
            if data_mode:
                if t == ".":
                    received.append("\n".join(buf))
                    data_mode, buf = False, []
                    await say("250 queued")
                else:
                    buf.append(t)
            elif t.upper().startswith(("EHLO", "HELO")):
                await say("250 sink")
            elif t.upper().startswith(("MAIL", "RCPT", "RSET")):
                await say("250 ok")
            elif t.upper() == "DATA":
                data_mode = True
                await say("354 go")
            elif t.upper() == "QUIT":
                await say("221 bye")
                break
            else:
                await say("250 ok")
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    cfg = SmtpConfig(host="127.0.0.1", port=port, user="", password="", sender="from@example.com", security="none")
    try:
        await asyncio.to_thread(send_email, cfg, "to@example.com", "Hello\r\nBcc: evil@example.com", "Body text")
    finally:
        server.close()
    assert len(received) == 1
    msg = received[0]
    assert "To: to@example.com" in msg and "Body text" in msg and "Bcc:" not in msg.split("\n\n")[0].replace("Subject: Hello Bcc: evil@example.com", "")


async def test_delivery_status_and_test_email_endpoints(env, monkeypatch):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)

    async def login(email):
        return {"Authorization": "Bearer " + (await c.post("/api/v1/auth/login", json={"email": email, "password": PW})).json()["access_token"]}
    emp = await login("emp@acme.io")
    assert (await c.get("/api/v1/notifications/delivery", headers=emp)).status_code == 403
    assert (await c.post("/api/v1/notifications/test-email", headers=emp)).status_code == 403
    r = await c.get("/api/v1/notifications/delivery", headers=ha)
    assert r.status_code == 200 and r.json()["smtp_configured"] is False and r.json()["email"] == {"pending": 0, "sent": 0, "failed": 0}
    assert (await c.post("/api/v1/notifications/test-email", headers=ha)).status_code == 409          # not configured
    assert (await c.get("/api/v1/notifications/delivery")).status_code == 401
    monkeypatch.setattr(mailer, "load_config", lambda: CFG)
    r = await c.post("/api/v1/notifications/test-email", headers=ha)
    assert r.status_code == 202
    rows = await email_rows(maker)
    assert len(rows) == 1 and rows[0].user_id == await uid(maker, "admin@acme.io") and rows[0].status == NotificationStatus.PENDING
    d = (await c.get("/api/v1/notifications/delivery", headers=ha)).json()
    assert d["smtp_configured"] is True and d["email"]["pending"] == 1 and "password" not in str(d).lower()
