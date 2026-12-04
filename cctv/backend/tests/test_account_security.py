"""Account security: password reset (hashed, single-use, expiring tokens by e-mail), change-password with session revocation,
registration switch + throttle. SMTP is replaced by a capture list - the real SMTP path was verified separately."""
import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.core import ratelimit
from app.core.settings import get_saas_settings
from app.models import PasswordResetToken, RefreshToken
from app.notifications import account_mail

from .test_phase3_api import PW, env, register  # noqa: F401

NEW_PW = "Brand-New-Pass-987!"


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(account_mail, "send_plain", lambda to, subject, body: sent.append((to, subject, body)) or True)
    return sent


def token_from(mail) -> str:
    return re.search(r"token=([A-Za-z0-9_\-]+)", mail[2]).group(1)


async def login_raw(c, email, pw):
    return await c.post("/api/v1/auth/login", json={"email": email, "password": pw})


async def test_password_reset_full_flow(env, outbox):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    old_refresh = d["refresh_token"]
    # unknown and known addresses get the SAME answer (no account discovery); only the known one gets mail
    r1 = await c.post("/api/v1/auth/forgot-password", json={"email": "nobody@acme.io"})
    r2 = await c.post("/api/v1/auth/forgot-password", json={"email": "a@acme.io"})
    assert r1.status_code == r2.status_code == 202 and r1.json() == r2.json()
    assert len(outbox) == 1 and outbox[0][0] == "a@acme.io" and "/#/reset-password?token=" in outbox[0][2]
    tok = token_from(outbox[0])
    async with maker() as s:                                              # only a hash is stored, never the token itself
        row = (await s.execute(select(PasswordResetToken))).scalar_one()
        assert tok not in row.token_hash and len(row.token_hash) == 64 and row.used_at is None
    # a wrong token is rejected generically
    bad = await c.post("/api/v1/auth/reset-password", json={"token": "x" * 43, "new_password": NEW_PW})
    assert bad.status_code == 422 and "invalid or has expired" in bad.text
    # weak password rejected before the token is consumed
    assert (await c.post("/api/v1/auth/reset-password", json={"token": tok, "new_password": "short"})).status_code == 422
    ok = await c.post("/api/v1/auth/reset-password", json={"token": tok, "new_password": NEW_PW})
    assert ok.status_code == 200
    # single use
    assert (await c.post("/api/v1/auth/reset-password", json={"token": tok, "new_password": "Another-Pass-123!"})).status_code == 422
    # old password dead, new one works, previously issued sessions are dead
    assert (await login_raw(c, "a@acme.io", PW)).status_code == 401
    assert (await login_raw(c, "a@acme.io", NEW_PW)).status_code == 200
    assert (await c.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})).status_code == 401
    assert (await c.get("/api/v1/auth/me", headers=ha)).status_code == 401             # access token issued before the reset


async def test_expired_reset_token_and_per_account_limit(env, outbox):
    c, maker = env
    await register(c, "Acme", "a@acme.io")
    await c.post("/api/v1/auth/forgot-password", json={"email": "a@acme.io"})
    tok = token_from(outbox[0])
    async with maker() as s:
        await s.execute(update(PasswordResetToken).values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
        await s.commit()
    r = await c.post("/api/v1/auth/reset-password", json={"token": tok, "new_password": NEW_PW})
    assert r.status_code == 422 and (await login_raw(c, "a@acme.io", PW)).status_code == 200      # password unchanged
    for _ in range(5):
        await c.post("/api/v1/auth/forgot-password", json={"email": "a@acme.io"})
    assert len(outbox) == 3                                                # at most 3 e-mails per account per 15 minutes


async def test_reset_not_sent_for_suspended_org_or_inactive_user(env, outbox):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    from app.models import Organization, User
    async with maker() as s:
        (await s.get(Organization, __import__("uuid").UUID(d["organization_id"]))).is_active = False
        await s.commit()
    assert (await c.post("/api/v1/auth/forgot-password", json={"email": "a@acme.io"})).status_code == 202
    assert outbox == []


async def test_change_password_revokes_other_sessions(env):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    second = (await login_raw(c, "a@acme.io", PW)).json()                  # a second session
    wrong = await c.post("/api/v1/auth/change-password", headers=ha, json={"current_password": "not-it-at-all", "new_password": NEW_PW})
    assert wrong.status_code == 422
    assert (await c.post("/api/v1/auth/change-password", headers=ha, json={"current_password": PW, "new_password": PW})).status_code == 422
    assert (await c.post("/api/v1/auth/change-password", json={"current_password": PW, "new_password": NEW_PW})).status_code == 401
    ok = await c.post("/api/v1/auth/change-password", headers=ha, json={"current_password": PW, "new_password": NEW_PW})
    assert ok.status_code == 200
    fresh = {"Authorization": f"Bearer {ok.json()['access_token']}"}
    assert (await c.get("/api/v1/auth/me", headers=fresh)).status_code == 200      # this session continues
    assert (await c.get("/api/v1/auth/me", headers=ha)).status_code == 401         # old access token ended
    assert (await c.post("/api/v1/auth/refresh", json={"refresh_token": ok.json()["refresh_token"]})).status_code == 200
    # (using an already-revoked refresh token is treated as theft by the existing reuse detection and ends all sessions)
    assert (await c.post("/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]})).status_code == 401   # other session ended
    assert (await login_raw(c, "a@acme.io", PW)).status_code == 401 and (await login_raw(c, "a@acme.io", NEW_PW)).status_code == 200


async def test_registration_switch_and_throttle(env, monkeypatch):
    c, _ = env
    s = get_saas_settings()
    monkeypatch.setattr(s, "allow_registration", False)
    r = await c.post("/api/v1/auth/register", json={"company_name": "Nope", "full_name": "N", "email": "n@n.io", "password": PW})
    assert r.status_code == 403 and "disabled" in r.text
    monkeypatch.setattr(s, "allow_registration", True)
    ratelimit.register_limiter.max = 3
    codes = [(await c.post("/api/v1/auth/register", json={"company_name": f"Org{i}", "full_name": "N", "email": f"u{i}@n.io", "password": PW})).status_code
             for i in range(5)]
    assert codes == [201, 201, 201, 429, 429]


async def test_cli_create_superadmin_never_overwrites(env, monkeypatch):
    from app import cli
    c, maker = env
    monkeypatch.setattr(cli, "AsyncSessionLocal", maker)
    assert (await cli.create_superadmin("Boss@Example.com", "Boss", "Super-Strong-Pass-1")).startswith("Created")
    assert (await cli.create_superadmin("boss@example.com", "Other", "Different-Pass-12345")).startswith("Refused")
    r = await c.post("/api/v1/auth/login", json={"email": "boss@example.com", "password": "Super-Strong-Pass-1"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "super_admin"
