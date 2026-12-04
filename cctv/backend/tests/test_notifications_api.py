"""Phase 6B: notification centre API, preferences, safe templates, de-duplicated creation and the vacancy notifier.

SQLite (always) + real PostgreSQL (when TEST_DATABASE_URL_* point at a *_test database). The PostgreSQL tests matter: the
de-duplication and preference upsert use dialect-specific INSERT ... ON CONFLICT.
"""
import asyncio
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.ratelimit import login_limiter
from app.core.security import hash_password
from app.main import app
from app.models import AuditLog, Notification, NotificationPreference, NotificationTemplate, Organization, User
from app.models.auth import Role
from app.models.notifications import NotificationChannel, NotificationStatus
from app.notifications.service import (EVENT_TYPES, create_in_app, render, render_notification)
from app.occupancy.notifier import dedupe_key_for, notify_vacancy

from .test_phase3_api import PW, env, make_user, register  # noqa: F401  (env is a fixture)

BACKEND = Path(__file__).resolve().parent.parent
SYNC, ASYNC = os.getenv("TEST_DATABASE_URL_SYNC", ""), os.getenv("TEST_DATABASE_URL_ASYNC", "")
PG_OK = bool(SYNC and ASYNC and SYNC.rsplit("/", 1)[-1].endswith("_test") and ASYNC.rsplit("/", 1)[-1].endswith("_test"))
needs_pg = pytest.mark.skipif(not PG_OK, reason="set TEST_DATABASE_URL_SYNC/_ASYNC to a PostgreSQL database ending in _test")
T0 = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
ROUTES = [("GET", "/api/v1/notifications"), ("GET", "/api/v1/notifications/unread-count"),
          ("POST", "/api/v1/notifications/read-all"), ("GET", "/api/v1/notifications/preferences"),
          ("PUT", "/api/v1/notifications/preferences"), ("POST", f"/api/v1/notifications/{uuid.uuid4()}/read")]


# ------------------------------------------------------------------------------------------------ helpers
async def uid(maker, email):
    async with maker() as s:
        return (await s.execute(select(User.id).where(User.email == email))).scalar_one()


async def seed(maker, org_id, user_id, n, *, read=0, start=0, subject="S", channel=NotificationChannel.IN_APP, key_prefix=None):
    """n notifications for one user, created_at strictly increasing (so ordering is deterministic)."""
    rows = []
    async with maker() as s:
        for i in range(n):
            row = Notification(organization_id=org_id, user_id=user_id, channel=channel, subject=f"{subject}{start + i}", body=f"b{start + i}",
                               status=NotificationStatus.READ if i < read else NotificationStatus.SENT,
                               read_at=T0 if i < read else None, created_at=T0 + timedelta(minutes=start + i),
                               resource_type="occupancy_event", resource_id=str(uuid.uuid4()),
                               dedupe_key=f"{key_prefix}{i}" if key_prefix else None)
            s.add(row)
            rows.append(row)
        await s.commit()
        ids = [r.id for r in rows]                                                                # ids exist only after the flush
    return ids


async def two_tenants(c, maker):
    ha, da = await register(c, "Acme", "a@acme.io")
    hb, db_ = await register(c, "Beta", "b@beta.io")
    return (ha, uuid.UUID(da["organization_id"]), await uid(maker, "a@acme.io"),
            hb, uuid.UUID(db_["organization_id"]), await uid(maker, "b@beta.io"))


# ------------------------------------------------------------------------------------------------ list / unread / read
async def test_list_is_own_newest_first_paginated_and_filtered(env):
    c, maker = env
    ha, oa, ua, hb, ob, ub = await two_tenants(c, maker)
    await seed(maker, oa, ua, 5, read=2)
    await seed(maker, ob, ub, 3, subject="B")
    await seed(maker, oa, ua, 2, subject="EMAIL", channel=NotificationChannel.EMAIL)            # never listed in the in-app inbox
    r = (await c.get("/api/v1/notifications", headers=ha)).json()
    assert r["total"] == 5 and [i["subject"] for i in r["items"]] == ["S4", "S3", "S2", "S1", "S0"]   # newest first
    p2 = (await c.get("/api/v1/notifications", headers=ha, params={"limit": 2, "offset": 2})).json()
    assert p2["total"] == 5 and [i["subject"] for i in p2["items"]] == ["S2", "S1"]
    un = (await c.get("/api/v1/notifications", headers=ha, params={"unread": True})).json()
    assert un["total"] == 3 and all(not i["is_read"] and i["read_at"] is None for i in un["items"])
    assert {i["subject"] for i in un["items"]} == {"S2", "S3", "S4"}
    assert (await c.get("/api/v1/notifications", headers=ha, params={"limit": 0})).status_code == 422
    assert (await c.get("/api/v1/notifications", headers=ha, params={"limit": 101})).status_code == 422
    assert (await c.get("/api/v1/notifications", headers=ha, params={"offset": -1})).status_code == 422
    assert (await c.get("/api/v1/notifications", headers=hb)).json()["total"] == 3


async def test_list_exposes_only_user_facing_fields(env):
    c, maker = env
    ha, oa, ua, *_ = await two_tenants(c, maker)
    await seed(maker, oa, ua, 1, key_prefix="secretkey")
    item = (await c.get("/api/v1/notifications", headers=ha)).json()["items"][0]
    assert set(item) == {"id", "subject", "body", "created_at", "read_at", "is_read", "resource_type", "resource_id"}
    text_ = str(item)
    assert "secretkey" not in text_ and str(ua) not in text_ and str(oa) not in text_


async def test_unread_count_mark_read_and_idempotence(env):
    c, maker = env
    ha, oa, ua, *_ = await two_tenants(c, maker)
    ids = await seed(maker, oa, ua, 4)
    assert (await c.get("/api/v1/notifications/unread-count", headers=ha)).json() == {"unread": 4}
    r1 = await c.post(f"/api/v1/notifications/{ids[0]}/read", headers=ha)
    assert r1.status_code == 200 and r1.json()["is_read"] is True and r1.json()["read_at"]
    assert (await c.get("/api/v1/notifications/unread-count", headers=ha)).json() == {"unread": 3}
    r2 = await c.post(f"/api/v1/notifications/{ids[0]}/read", headers=ha)                      # idempotent: same read time, no change
    assert r2.status_code == 200 and r2.json()["read_at"] == r1.json()["read_at"]
    assert (await c.get("/api/v1/notifications/unread-count", headers=ha)).json() == {"unread": 3}
    async with maker() as s:
        n = await s.get(Notification, ids[0])
        assert n.status == NotificationStatus.READ and n.read_at is not None
    assert (await c.post(f"/api/v1/notifications/{uuid.uuid4()}/read", headers=ha)).status_code == 404
    assert (await c.post("/api/v1/notifications/not-a-uuid/read", headers=ha)).status_code == 422


async def test_read_all_only_touches_my_unread(env):
    c, maker = env
    ha, oa, ua, hb, ob, ub = await two_tenants(c, maker)
    mgr = await make_user(c, ha, "m@acme.io", "manager")
    um = await uid(maker, "m@acme.io")
    await seed(maker, oa, ua, 4, read=1)
    await seed(maker, oa, um, 3)                                                                  # same organization, other user
    await seed(maker, ob, ub, 2)                                                                  # other organization
    await seed(maker, oa, ua, 2, channel=NotificationChannel.EMAIL)                               # my e-mail rows are not in-app
    assert (await c.post("/api/v1/notifications/read-all", headers=ha)).json() == {"updated": 3}
    assert (await c.get("/api/v1/notifications/unread-count", headers=ha)).json() == {"unread": 0}
    assert (await c.post("/api/v1/notifications/read-all", headers=ha)).json() == {"updated": 0}   # second call: nothing left
    assert (await c.get("/api/v1/notifications/unread-count", headers=mgr)).json() == {"unread": 3}
    assert (await c.get("/api/v1/notifications/unread-count", headers=hb)).json() == {"unread": 2}
    async with maker() as s:                                                                      # untouched: e-mail rows stay unread
        em = (await s.execute(select(Notification).where(Notification.channel == NotificationChannel.EMAIL))).scalars().all()
        assert len(em) == 2 and all(n.read_at is None and n.status == NotificationStatus.SENT for n in em)


# ------------------------------------------------------------------------------------------------ isolation / permissions
async def test_cross_user_and_cross_tenant_ids_are_404(env):
    c, maker = env
    ha, oa, ua, hb, ob, ub = await two_tenants(c, maker)
    mgr = await make_user(c, ha, "m@acme.io", "manager")
    um = await uid(maker, "m@acme.io")
    mine, mgrs, theirs = (await seed(maker, oa, ua, 1))[0], (await seed(maker, oa, um, 1))[0], (await seed(maker, ob, ub, 1))[0]
    assert (await c.post(f"/api/v1/notifications/{mine}/read", headers=ha)).status_code == 200
    assert (await c.post(f"/api/v1/notifications/{mgrs}/read", headers=ha)).status_code == 404      # same organization, other user
    assert (await c.post(f"/api/v1/notifications/{theirs}/read", headers=ha)).status_code == 404    # other organization
    assert (await c.post(f"/api/v1/notifications/{mine}/read", headers=hb)).status_code == 404
    assert (await c.post(f"/api/v1/notifications/{mine}/read", headers=mgr)).status_code == 404
    async with maker() as s:                                                                       # nothing was modified by the 404s
        assert (await s.get(Notification, mgrs)).read_at is None and (await s.get(Notification, theirs)).read_at is None
    assert (await c.get("/api/v1/notifications/unread-count", headers=mgr)).json() == {"unread": 1}


async def test_authentication_required_and_any_member_has_an_inbox(env):
    c, maker = env
    for method, path in ROUTES:
        assert (await c.request(method, path, json={"items": []} if method == "PUT" else None)).status_code == 401, (method, path)
    ha, oa, ua, *_ = await two_tenants(c, maker)
    emp = await make_user(c, ha, "e@acme.io", "employee")                          # employee: no cameras/occupancy permissions at all
    viewer = await make_user(c, ha, "v@acme.io", "viewer")
    for h in (emp, viewer):                                                       # no extra permission needed for one's own inbox
        assert (await c.get("/api/v1/notifications", headers=h)).status_code == 200
        assert (await c.get("/api/v1/notifications/unread-count", headers=h)).status_code == 200
        assert (await c.get("/api/v1/notifications/preferences", headers=h)).status_code == 200
    # a deactivated user is locked out
    async with maker() as s:
        (await s.execute(select(User).where(User.email == "e@acme.io"))).scalar_one().is_active = False
        await s.commit()
    assert (await c.get("/api/v1/notifications", headers=emp)).status_code == 401


async def test_platform_account_has_empty_inbox_and_no_preferences_write(env):
    c, maker = env
    ha, oa, ua, *_ = await two_tenants(c, maker)
    await seed(maker, oa, ua, 2)
    async with maker() as s:
        s.add(User(email="root@platform.io", hashed_password=hash_password(PW), full_name="Root", role=Role.SUPER_ADMIN))
        await s.commit()
    root = {"Authorization": "Bearer " + (await c.post("/api/v1/auth/login", json={"email": "root@platform.io", "password": PW})).json()["access_token"]}
    assert (await c.get("/api/v1/notifications", headers=root)).json() == {"items": [], "total": 0}      # never sees tenant data
    assert (await c.get("/api/v1/notifications/unread-count", headers=root)).json() == {"unread": 0}
    assert (await c.post("/api/v1/notifications/read-all", headers=root)).json() == {"updated": 0}
    assert (await c.put("/api/v1/notifications/preferences", headers=root, json={"items": [{"event_type": "seat_vacant", "in_app": True, "email": False}]})).status_code == 403
    assert (await c.get("/api/v1/notifications/unread-count", headers=ha)).json() == {"unread": 2}


# ------------------------------------------------------------------------------------------------ preferences
async def test_preferences_defaults_in_app_on_email_off(env):
    c, _ = env
    ha, _ = await register(c, "Acme", "a@acme.io")
    prefs = (await c.get("/api/v1/notifications/preferences", headers=ha)).json()
    assert [p["event_type"] for p in prefs] == list(EVENT_TYPES)
    assert all(p["in_app"] is True and p["email"] is False and p["is_default"] is True and p["description"] for p in prefs)


async def test_preferences_upsert_roundtrip_per_user_and_audited(env):
    c, maker = env
    ha, oa, ua, hb, ob, ub = await two_tenants(c, maker)
    mgr = await make_user(c, ha, "m@acme.io", "manager")
    put = await c.put("/api/v1/notifications/preferences", headers=ha, json={"items": [
        {"event_type": "seat_vacant", "in_app": False, "email": True}]})
    assert put.status_code == 200
    got = {p["event_type"]: p for p in put.json()}
    assert (got["seat_vacant"]["in_app"], got["seat_vacant"]["email"], got["seat_vacant"]["is_default"]) == (False, True, False)
    assert got["camera_offline"]["is_default"] is True and got["camera_offline"]["in_app"] is True      # untouched types keep defaults
    again = await c.put("/api/v1/notifications/preferences", headers=ha, json={"items": [
        {"event_type": "seat_vacant", "in_app": True, "email": False}, {"event_type": "camera_offline", "in_app": False, "email": False}]})
    assert {p["event_type"]: (p["in_app"], p["email"]) for p in again.json()} == {
        "seat_vacant": (True, False), "seat_vacant_long": (True, False), "camera_offline": (False, False)}
    async with maker() as s:                                                                       # updated in place, never duplicated
        rows = (await s.execute(select(NotificationPreference).where(NotificationPreference.user_id == ua))).scalars().all()
        assert len(rows) == 2 and all(r.organization_id == oa for r in rows)
        audit = (await s.execute(select(AuditLog).where(AuditLog.action == "notification.preferences.update"))).scalars().all()
        assert len(audit) == 2 and all(a.user_id == ua for a in audit)
    # strictly per user and per tenant
    for h in (mgr, hb):
        assert all(p["is_default"] for p in (await c.get("/api/v1/notifications/preferences", headers=h)).json())
    async with maker() as s:
        assert (await s.execute(select(NotificationPreference).where(NotificationPreference.user_id.in_([ub])))).scalars().all() == []


@pytest.mark.parametrize("payload", [
    {"items": []},                                                                                   # empty
    {"items": [{"event_type": "nonsense", "in_app": True, "email": False}]},                         # unknown type
    {"items": [{"event_type": "seat_vacant", "in_app": True, "email": False}] * 2},                  # duplicate type
    {"items": [{"event_type": "seat_vacant", "in_app": "maybe", "email": False}]},                   # not a boolean
    {"items": [{"event_type": "seat_vacant", "in_app": True}]},                                       # missing field
    {"nope": 1},
])
async def test_preferences_validation(env, payload):
    c, _ = env
    ha, _ = await register(c, "Acme", "a@acme.io")
    assert (await c.put("/api/v1/notifications/preferences", headers=ha, json=payload)).status_code == 422


# ------------------------------------------------------------------------------------------------ immediate consistency
@pytest_asyncio.fixture
async def env_late_teardown():
    """get_db whose teardown NEVER commits: only what the endpoint itself commits survives (the Phase 5 register race)."""
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _get_db():
        async with maker() as s:
            yield s
            await s.rollback()

    app.dependency_overrides[get_db] = _get_db
    login_limiter._fails.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        yield client, maker
    app.dependency_overrides.clear()
    await engine.dispose()


async def test_mutations_commit_before_responding(env_late_teardown):
    c, maker = env_late_teardown
    r = await c.post("/api/v1/auth/register", json={"company_name": "Late", "full_name": "A", "email": "l@late.io", "password": PW})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    org, user = r.json()["organization_id"], await uid(maker, "l@late.io")
    ids = await seed(maker, uuid.UUID(org), user, 3)
    assert (await c.post(f"/api/v1/notifications/{ids[0]}/read", headers=h)).status_code == 200
    assert (await c.get("/api/v1/notifications/unread-count", headers=h)).json() == {"unread": 2}   # visible to the very next request
    assert (await c.post("/api/v1/notifications/read-all", headers=h)).json() == {"updated": 2}
    assert (await c.get("/api/v1/notifications/unread-count", headers=h)).json() == {"unread": 0}
    assert (await c.put("/api/v1/notifications/preferences", headers=h, json={"items": [
        {"event_type": "seat_vacant", "in_app": False, "email": True}]})).status_code == 200
    assert (await c.get("/api/v1/notifications/preferences", headers=h)).json()[0]["in_app"] is False


# ------------------------------------------------------------------------------------------------ safe template rendering
def test_render_substitutes_only_allowed_placeholders_in_one_pass():
    vals = {"seat_label": "A1", "workstation_name": "Row {{seat_label}}", "secret": "NOPE"}
    allowed = {"seat_label", "workstation_name"}
    assert render("Seat {{seat_label}} / {{ workstation_name }}", vals, allowed) == "Seat A1 / Row {{seat_label}}"   # values never re-expanded
    assert render("{{secret}} {{unknown}} {seat_label} {{seat_label.__class__}} {{ }}", vals, allowed) == \
        "{{secret}} {{unknown}} {seat_label} {{seat_label.__class__}} {{ }}"                                           # left literal
    assert render("", vals, allowed) == "" and render(None, vals, allowed) == ""


def test_render_notification_cleans_output_and_defaults_match_the_original_wording():
    vals = {"seat_label": "A1\r\nBcc: evil@x.io", "workstation_name": "Row\x001", "confirmed_at": "2026-03-01 12:00:00", "confirm_seconds": "5"}
    subject, body = render_notification("seat_vacant", None, vals)
    assert "\n" not in subject and "\r" not in subject and subject.startswith("Seat vacant: A1")        # header-injection safe
    assert "\x00" not in body
    plain = render_notification("seat_vacant", None, {"seat_label": "A1", "workstation_name": "Row 1", "confirmed_at": "2026-03-01 12:00:00", "confirm_seconds": "5"})
    assert plain == ("Seat vacant: A1", "A1 (Row 1) has been vacant since 2026-03-01 12:00:00 UTC (confirmed after 5 s).")
    tpl = NotificationTemplate(subject="x" * 2000, body="y" * 9000, event_type="seat_vacant", channel=NotificationChannel.IN_APP, name="n")
    s2, b2 = render_notification("seat_vacant", tpl, vals)
    assert len(s2) == 512 and len(b2) == 4000


# ------------------------------------------------------------------------------------------------ creation + the vacancy notifier
async def tenant_with_people(c, maker):
    ha, d = await register(c, "Acme", "admin@acme.io")
    await make_user(c, ha, "mgr@acme.io", "manager")
    await make_user(c, ha, "lead@acme.io", "team_lead")
    await make_user(c, ha, "emp@acme.io", "employee")
    return ha, uuid.UUID(d["organization_id"])


async def vacate(maker, org, event_id=None, roles="company_admin,manager"):
    event_id = event_id or uuid.uuid4()
    async with maker() as s:
        n = await notify_vacancy(s, org_id=org, event_id=event_id, seat_label="A1", workstation_name="Row 1", confirmed_at=T0,
                                 confirm_seconds=5.0, roles_csv=roles)
        await s.commit()
    return n, event_id


async def rows_for(maker, org):
    async with maker() as s:
        return (await s.execute(select(Notification).where(Notification.organization_id == org).order_by(Notification.user_id))).scalars().all()


async def test_default_notify_roles_behaviour_is_unchanged_and_deduplicated(env):
    c, maker = env
    _, org = await tenant_with_people(c, maker)
    n, ev = await vacate(maker, org)
    assert n == 2                                                                       # company_admin + manager only
    rows = await rows_for(maker, org)
    assert {r.user_id for r in rows} == {await uid(maker, "admin@acme.io"), await uid(maker, "mgr@acme.io")}
    r = rows[0]
    assert (r.channel, r.status, r.sent_at.replace(tzinfo=None), r.resource_type, r.resource_id) == (NotificationChannel.IN_APP, NotificationStatus.SENT, T0.replace(tzinfo=None), "occupancy_event", str(ev))   # SQLite returns naive datetimes
    assert r.dedupe_key == dedupe_key_for(ev) and r.subject == "Seat vacant: A1" and r.attempts == 0 and r.rule_id is None
    assert r.body == "A1 (Row 1) has been vacant since 2026-03-01 12:00:00 UTC (confirmed after 5 s)."
    assert (await vacate(maker, org, ev))[0] == 0 and len(await rows_for(maker, org)) == 2     # same event again: nothing new
    assert (await vacate(maker, org))[0] == 2 and len(await rows_for(maker, org)) == 4         # a different event: new notifications
    assert (await vacate(maker, org, roles="viewer,super_admin,nonsense"))[0] == 0              # nobody configured: nothing (super admin never)


async def test_preferences_are_respected_and_email_is_never_created(env):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    mgr = {"Authorization": "Bearer " + (await c.post("/api/v1/auth/login", json={"email": "mgr@acme.io", "password": PW})).json()["access_token"]}
    await c.put("/api/v1/notifications/preferences", headers=mgr, json={"items": [{"event_type": "seat_vacant", "in_app": False, "email": True}]})
    n, _ = await vacate(maker, org)
    assert n == 1                                                                       # the manager opted out of in-app
    rows = await rows_for(maker, org)
    assert [r.user_id for r in rows] == [await uid(maker, "admin@acme.io")]
    assert all(r.channel == NotificationChannel.IN_APP for r in rows)                  # e-mail opt-in stores a choice; nothing is sent in 6B
    async with maker() as s:
        assert (await s.execute(select(Notification).where(Notification.channel == NotificationChannel.EMAIL))).scalars().all() == []


async def test_active_template_is_used_with_safe_placeholders(env):
    c, maker = env
    _, org = await tenant_with_people(c, maker)
    async with maker() as s:
        s.add(NotificationTemplate(organization_id=org, name="off", event_type="seat_vacant", channel=NotificationChannel.IN_APP, subject="OLD", body="OLD", is_active=False))
        tpl = NotificationTemplate(organization_id=org, name="on", event_type="seat_vacant", channel=NotificationChannel.IN_APP,
                                   subject="Desk {{seat_label}} empty", body="{{workstation_name}} since {{confirmed_at}} {{unknown}} {{seat_label}}", is_active=True)
        s.add(tpl)
        await s.commit()
        tid = tpl.id
    await vacate(maker, org)
    r = (await rows_for(maker, org))[0]
    assert r.subject == "Desk A1 empty" and r.body == "Row 1 since 2026-03-01 12:00:00 {{unknown}} A1" and r.template_id == tid
    # another organization's template is never used
    other, _ = await register(c, "Other", "o@other.io")
    o_org = uuid.UUID((await c.get("/api/v1/auth/me", headers=other)).json()["user"]["organization_id"])
    await vacate(maker, o_org)
    assert (await rows_for(maker, o_org))[0].subject == "Seat vacant: A1" and (await rows_for(maker, o_org))[0].template_id is None


async def test_legacy_rows_are_preserved_and_never_duplicated(env):
    c, maker = env
    _, org = await tenant_with_people(c, maker)
    ev = uuid.uuid4()
    admin = await uid(maker, "admin@acme.io")
    async with maker() as s:                                                           # a pre-6B row: no dedupe key, identified by resource
        s.add(Notification(organization_id=org, user_id=admin, channel=NotificationChannel.IN_APP, subject="legacy", body="legacy body",
                           status=NotificationStatus.SENT, sent_at=T0, resource_type="occupancy_event", resource_id=str(ev)))
        await s.commit()
    assert (await vacate(maker, org, ev))[0] == 1                                       # only the manager is new; the admin already has it
    rows = await rows_for(maker, org)
    legacy = [r for r in rows if r.subject == "legacy"]
    assert len(legacy) == 1 and legacy[0].dedupe_key is None and legacy[0].body == "legacy body" and len(rows) == 2


async def test_create_in_app_is_idempotent_at_the_database_level(env):
    c, maker = env
    _, org = await tenant_with_people(c, maker)
    admin, mgr = await uid(maker, "admin@acme.io"), await uid(maker, "mgr@acme.io")
    kw = dict(org_id=org, dedupe_key="k:1", subject="s", body="b", resource_type=None, resource_id=None, sent_at=T0)
    async with maker() as s:
        assert await create_in_app(s, user_ids=[admin, admin, mgr], **kw) == 2         # duplicates inside one call collapse
        assert await create_in_app(s, user_ids=[admin, mgr], **kw) == 0                # a repeat inserts nothing and raises nothing
        assert await create_in_app(s, user_ids=[admin], **{**kw, "dedupe_key": "k:2"}) == 1
        await s.commit()
    assert len(await rows_for(maker, org)) == 3


# ------------------------------------------------------------------------------------------------ real PostgreSQL
def _alembic(*args):
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env={**os.environ, "ALEMBIC_DATABASE_URL": SYNC}, capture_output=True, text=True)


@pytest_asyncio.fixture
async def pg_client():
    assert _alembic("upgrade", "head").returncode == 0
    engine = create_async_engine(ASYNC)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _get_db():
        async with maker() as s:
            try:
                yield s
                await s.commit()
            except Exception:
                await s.rollback()
                raise

    app.dependency_overrides[get_db] = _get_db
    login_limiter._fails.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        yield client, maker, engine
    app.dependency_overrides.clear()
    await engine.dispose()


async def _pg_cleanup(engine, *org_ids):
    async with engine.begin() as conn:
        for o in org_ids:
            await conn.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": uuid.UUID(str(o))})


@needs_pg
async def test_pg_api_end_to_end_with_upsert_and_isolation(pg_client):
    c, maker, engine = pg_client
    tag = uuid.uuid4().hex[:8]
    ha, da = await register(c, f"PG A {tag}", f"a-{tag}@example.com")
    hb, db_ = await register(c, f"PG B {tag}", f"b-{tag}@example.com")
    ua, ub = await uid(maker, f"a-{tag}@example.com"), await uid(maker, f"b-{tag}@example.com")
    try:
        ids = await seed(maker, uuid.UUID(da["organization_id"]), ua, 5, read=1)
        theirs = (await seed(maker, uuid.UUID(db_["organization_id"]), ub, 1))[0]
        assert (await c.get("/api/v1/notifications", headers=ha)).json()["total"] == 5
        assert (await c.get("/api/v1/notifications", headers=ha, params={"unread": True, "limit": 2})).json()["total"] == 4
        assert (await c.post(f"/api/v1/notifications/{ids[1]}/read", headers=ha)).status_code == 200
        assert (await c.post(f"/api/v1/notifications/{theirs}/read", headers=ha)).status_code == 404       # cross-tenant on real PostgreSQL
        assert (await c.post("/api/v1/notifications/read-all", headers=ha)).json() == {"updated": 3}
        assert (await c.get("/api/v1/notifications/unread-count", headers=hb)).json() == {"unread": 1}
        for want in (False, True):                                                                          # PostgreSQL ON CONFLICT DO UPDATE
            r = await c.put("/api/v1/notifications/preferences", headers=ha, json={"items": [{"event_type": "camera_offline", "in_app": want, "email": not want}]})
            assert r.status_code == 200 and {p["event_type"]: p["in_app"] for p in r.json()}["camera_offline"] is want
        async with maker() as s:
            assert len((await s.execute(select(NotificationPreference).where(NotificationPreference.user_id == ua))).scalars().all()) == 1
    finally:
        await _pg_cleanup(engine, da["organization_id"], db_["organization_id"])


@needs_pg
async def test_pg_concurrent_vacancy_notifications_never_duplicate(pg_client):
    c, maker, engine = pg_client
    tag = uuid.uuid4().hex[:8]
    ha, da = await register(c, f"PG C {tag}", f"c-{tag}@example.com")
    await make_user(c, ha, f"m-{tag}@example.com", "manager")
    org, ev = uuid.UUID(da["organization_id"]), uuid.uuid4()
    try:
        results = await asyncio.gather(*[vacate(maker, org, ev) for _ in range(8)])               # 8 concurrent producers, same event
        assert sum(n for n, _ in results) == 2                                                     # admin + manager, exactly once each
        assert len(await rows_for(maker, org)) == 2
        assert (await vacate(maker, org))[0] == 2 and len(await rows_for(maker, org)) == 4         # a new event still notifies
    finally:
        await _pg_cleanup(engine, org)
