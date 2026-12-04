"""Phase 6D: alert-rule and template APIs, rule-aware vacancy notifications, long-vacancy and camera-offline evaluator."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import Notification
from app.models.cameras import CameraRegistry, CameraStatus
from app.models.notifications import AlertRule, NotificationChannel
from app.models.occupancy import EventType, OccupancyEvent, Seat, Workstation
from app.notifications.alerts import evaluate
from app.occupancy.notifier import notify_vacancy

from .test_notifications_api import T0, tenant_with_people, uid  # noqa: F401
from .test_phase3_api import PW, env  # noqa: F401

NOW = datetime(2026, 3, 1, 15, 0, tzinfo=timezone.utc)


async def login(c, email):
    return {"Authorization": "Bearer " + (await c.post("/api/v1/auth/login", json={"email": email, "password": PW})).json()["access_token"]}


async def make_seat(maker, org, label="A1", team=None, camera=None):
    async with maker() as s:
        ws = Workstation(organization_id=org, name="Row 1", camera_id=camera, team_id=team)
        s.add(ws)
        await s.flush()
        seat = Seat(organization_id=org, workstation_id=ws.id, label=label)
        s.add(seat)
        await s.commit()
        return seat.id, ws.id


async def open_event(maker, org, seat_id, confirmed):
    async with maker() as s:
        ev = OccupancyEvent(organization_id=org, seat_id=seat_id, event_type=EventType.SEAT_EMPTY_START, started_at=confirmed,
                            confirmed_at=confirmed, is_open=True)
        s.add(ev)
        await s.commit()
        return ev.id


async def notes(maker, org):
    async with maker() as s:
        return (await s.execute(select(Notification).where(Notification.organization_id == org))).scalars().all()


async def test_rule_crud_validation_and_isolation(env):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    hb = {"Authorization": "Bearer " + (await c.post("/api/v1/auth/register", json={"organization_name": "Beta", "email": "b@beta.io", "password": PW, "full_name": "B"})).json()["access_token"]} \
        if False else None
    base = {"name": "Long", "event_type": "seat_vacant_long", "threshold_seconds": 600}
    r = await c.post("/api/v1/alert-rules", headers=ha, json=base)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["recipient_roles"] == "company_admin,manager" and r.json()["channels"] == "in_app"
    assert (await c.post("/api/v1/alert-rules", headers=ha, json=base)).status_code == 409                       # duplicate name
    bad = [{**base, "name": "x", "threshold_seconds": None},                                                      # long needs threshold
           {**base, "name": "y", "channels": "sms"}, {**base, "name": "z", "recipient_roles": "nobody"},
           {**base, "name": "w", "seat_id": str(uuid.uuid4()), "team_id": str(uuid.uuid4())},                    # two scopes
           {"name": "c", "event_type": "camera_offline", "seat_id": str(uuid.uuid4())},
           {**base, "name": "t", "threshold_seconds": 0}, {**base, "name": "q", "event_type": "bogus"}]
    for b in bad:
        assert (await c.post("/api/v1/alert-rules", headers=ha, json=b)).status_code == 422, b
    assert (await c.post("/api/v1/alert-rules", headers=ha, json={**base, "name": "foreign", "seat_id": str(uuid.uuid4())})).status_code == 422   # not in org
    assert (await c.patch(f"/api/v1/alert-rules/{rid}", headers=ha, json={"is_active": False, "channels": "in_app,email"})).json()["is_active"] is False
    assert len((await c.get("/api/v1/alert-rules", headers=ha)).json()) == 1
    emp = await login(c, "emp@acme.io")
    assert (await c.get("/api/v1/alert-rules", headers=emp)).status_code == 403
    assert (await c.post("/api/v1/alert-rules", headers=emp, json={**base, "name": "e"})).status_code == 403
    assert (await c.get("/api/v1/alert-rules")).status_code == 401
    # another tenant cannot see or modify it
    from .test_phase3_api import register
    hb, _ = await register(c, "Beta", "b@beta.io")
    assert (await c.get("/api/v1/alert-rules", headers=hb)).json() == []
    assert (await c.get(f"/api/v1/alert-rules/{rid}", headers=hb)).status_code == 404
    assert (await c.patch(f"/api/v1/alert-rules/{rid}", headers=hb, json={"is_active": True})).status_code == 404


async def test_template_crud_placeholder_validation_and_single_active(env):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    cat = (await c.get("/api/v1/notification-templates/catalog", headers=ha)).json()
    assert {x["event_type"] for x in cat} == {"seat_vacant", "seat_vacant_long", "camera_offline"}
    t = {"name": "T1", "event_type": "seat_vacant", "channel": "in_app", "subject": "Empty {{seat_label}}", "body": "{{workstation_name}}"}
    r = await c.post("/api/v1/notification-templates", headers=ha, json=t)
    assert r.status_code == 201 and r.json()["channel"] == "in_app"
    assert (await c.post("/api/v1/notification-templates", headers=ha, json={**t, "name": "T2"})).status_code == 409       # 2nd active
    assert (await c.post("/api/v1/notification-templates", headers=ha, json={**t, "name": "T3", "is_active": False})).status_code == 201
    assert (await c.post("/api/v1/notification-templates", headers=ha, json={**t, "name": "T4", "channel": "email", "body": "{{evil}}"})).status_code == 422
    assert (await c.patch(f"/api/v1/notification-templates/{r.json()['id']}", headers=ha, json={"body": "{{nope}}"})).status_code in (400, 422)
    assert (await c.patch(f"/api/v1/notification-templates/{r.json()['id']}", headers=ha, json={"body": "Seat {{seat_label}} free"})).json()["body"] == "Seat {{seat_label}} free"
    assert (await c.get("/api/v1/notification-templates", headers=await login(c, "emp@acme.io"))).status_code == 403


async def test_rule_replaces_default_roles_and_respects_scope_and_cooldown(env):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    seat1, _ = await make_seat(maker, org, "A1")
    seat2, _ = await make_seat(maker, org, "B1")
    r = await c.post("/api/v1/alert-rules", headers=ha, json={"name": "lead only", "event_type": "seat_vacant", "recipient_roles": "team_lead",
                                                              "seat_id": str(seat1), "cooldown_seconds": 600})
    assert r.status_code == 201

    async def vac(seat, at=T0):
        ev = uuid.uuid4()
        async with maker() as s:
            n = await notify_vacancy(s, org_id=org, event_id=ev, seat_label="X", workstation_name="W", confirmed_at=at,
                                     confirm_seconds=5, roles_csv="company_admin,manager", seat_id=seat)
            await s.commit()
        return n, ev

    n, ev = await vac(seat1)
    assert n == 1                                                         # rule recipients (team lead) replace admin+manager
    assert [x.user_id for x in await notes(maker, org)] == [await uid(maker, "lead@acme.io")]
    assert (await notes(maker, org))[0].rule_id is not None
    # cooldown: a second vacancy of the same seat shortly after (event 1 was marked notified) is suppressed
    async with maker() as s:
        e = (await s.execute(select(OccupancyEvent))).scalars().all()
    async with maker() as s:
        s.add(OccupancyEvent(id=ev, organization_id=org, seat_id=seat1, event_type=EventType.SEAT_EMPTY_START, started_at=T0,
                             confirmed_at=T0, is_open=False, notified_at=T0))
        await s.commit()
    assert (await vac(seat1, T0 + timedelta(minutes=5)))[0] == 0
    assert (await vac(seat1, T0 + timedelta(minutes=20)))[0] == 1         # outside the cooldown
    # a rule scoped to seat1 does not apply to seat2, and with rules present the default roles are NOT used as fallback
    assert (await vac(seat2))[0] == 0


async def test_long_vacancy_evaluator_threshold_dedupe_and_cooldown(env):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    seat, _ = await make_seat(maker, org)
    await open_event(maker, org, seat, NOW - timedelta(minutes=5))
    assert (await c.post("/api/v1/alert-rules", headers=ha, json={"name": "10min", "event_type": "seat_vacant_long", "threshold_seconds": 600})).status_code == 201
    assert (await evaluate(maker, NOW))["long_vacancy"] == 0              # only 5 minutes vacant
    later = NOW + timedelta(minutes=6)                                    # now 11 minutes
    out = await evaluate(maker, later)
    assert out["long_vacancy"] == 2                                       # admin + manager (default roles)
    n = await notes(maker, org)
    assert len(n) == 2 and all("11 minutes" in x.body and x.resource_type == "seat" and x.channel == NotificationChannel.IN_APP for x in n)
    assert (await evaluate(maker, later + timedelta(minutes=30)))["long_vacancy"] == 0     # same event: never again
    assert len(await notes(maker, org)) == 2


async def test_camera_offline_evaluator(env):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    async with maker() as s:
        cam = CameraRegistry(organization_id=org, name="Lobby", host="h.example.com", status=CameraStatus.OFFLINE,
                             last_seen_at=NOW - timedelta(minutes=10), is_active=True)
        ok = CameraRegistry(organization_id=org, name="Fine", host="h2.example.com", status=CameraStatus.ONLINE, is_active=True)
        s.add_all([cam, ok])
        await s.commit()
    assert (await c.post("/api/v1/alert-rules", headers=ha, json={"name": "offline", "event_type": "camera_offline", "threshold_seconds": 120})).status_code == 201
    assert (await evaluate(maker, NOW))["camera_offline"] == 2
    n = await notes(maker, org)
    assert all("Lobby" in x.subject for x in n) and len(n) == 2
    assert (await evaluate(maker, NOW + timedelta(minutes=1)))["camera_offline"] == 0       # same outage: no repeat
    assert len(await notes(maker, org)) == 2
