"""Phase 5 engine tests (SQLite + fake detector/runtime + fake clock). Real-PostgreSQL proof lives in test_postgres_live.py."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.database import Base
from app.models import (CameraRegistry, Notification, OccupancyEvent, OccupancyPolicy, OccupancyRecord, Organization,
                        Seat, User, Workstation)
from app.models.auth import Role
from app.models.occupancy import SeatStatus
from app.occupancy.engine import OccupancyEngine

BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)
ROI = (0.1, 0.1, 0.5, 0.9)
IN = [0.2, 0.2, 0.4, 0.8]


class Clock:
    t = 1000.0


class FakeDetector:
    status = "running on GPU"

    def __init__(self):
        self.on: set[str] = set()
        self.listeners = []

    def is_enabled(self, k): return k in self.on
    def add_listener(self, cb): self.listeners.append(cb)
    def remove_listener(self, cb): self.listeners.remove(cb)


class FakeRuntime:
    def __init__(self): self.state = "LIVE"
    def info(self, _): return {"state": self.state}


def b(name, conf=0.9, box=IN):
    return {"name": name, "conf": conf, "box": box}


@pytest_asyncio.fixture
async def env(tmp_path):
    eng = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'occ.db'}")
    async with eng.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(eng, expire_on_commit=False)
    clk, det, rt = Clock(), FakeDetector(), FakeRuntime()
    ids = {}
    async with maker() as s:
        org = Organization(name="A", slug="a")
        s.add(org)
        await s.flush()
        cam = CameraRegistry(organization_id=org.id, name="c", host="h")
        s.add(cam)
        await s.flush()
        ws = Workstation(organization_id=org.id, name="Desk row 1", camera_id=cam.id)
        s.add(ws)
        await s.flush()
        seat = Seat(workstation_id=ws.id, organization_id=org.id, label="A1", roi_x1=ROI[0], roi_y1=ROI[1], roi_x2=ROI[2], roi_y2=ROI[3])
        s.add(seat)
        s.add_all([User(organization_id=org.id, email="m@a.test", hashed_password="x", full_name="M", role=Role.MANAGER),
                   User(organization_id=org.id, email="v@a.test", hashed_password="x", full_name="V", role=Role.VIEWER)])
        await s.commit()
        ids = dict(org=org.id, cam=cam.id, ws=ws.id, seat=seat.id)
    det.on.add(str(ids["cam"]))

    def make():
        e = OccupancyEngine(maker, rt, det, mono=lambda: clk.t, now=lambda: BASE + timedelta(seconds=clk.t),
                            snapshot_dir=tmp_path / "snaps", queue_size=500)
        e.max_attempts, e.retry_delay = 2, 0.0
        return e

    engine = make()
    await engine.reload()

    async def drain(e=None):
        e = e or engine
        while not e._jobs.empty():
            await e._run_job(e._jobs.get_nowait())

    async def feed(name, t0, t1, step=0.25, e=None, key=None):
        e = e or engine
        t = t0
        while t <= t1 + 1e-9:
            clk.t = t
            e.process(key or str(ids["cam"]), [b(name)] if name else [], t, b"\xff\xd8not-a-real-jpeg")
            t += step
        await drain(e)

    class E:  # namespace
        pass
    r = E()
    r.maker, r.clk, r.det, r.rt, r.ids, r.engine, r.make, r.drain, r.feed = maker, clk, det, rt, ids, engine, make, drain, feed
    yield r
    await eng.dispose()


async def events(env):
    async with env.maker() as s:
        return (await s.execute(select(OccupancyEvent).order_by(OccupancyEvent.started_at))).scalars().all()


async def count(env, model):
    async with env.maker() as s:
        return (await s.execute(select(func.count()).select_from(model))).scalar_one()


# ------------------------------------------------------------------ workflow
async def test_full_lifecycle_event_timer_notification_snapshot_and_few_writes(env):
    await env.feed("OCCUPIED", 1000, 1010)
    await env.feed("EMPTY", 1010.25, 1014.75)
    assert await events(env) == []                       # nothing before 5 s
    await env.feed("EMPTY", 1015.0, 1060.0)              # 45 s more of the same vacancy
    evs = await events(env)
    assert len(evs) == 1 and evs[0].is_open and evs[0].event_type.value == "seat_empty_start"
    assert (evs[0].confirmed_at - evs[0].started_at).total_seconds() == pytest.approx(5.0, abs=0.01)
    assert evs[0].snapshot_path and (env.engine.snapshot_dir / evs[0].snapshot_path).is_file()
    async with env.maker() as s:
        notes = (await s.execute(select(Notification))).scalars().all()
        seat = await s.get(Seat, env.ids["seat"])
    assert len(notes) == 1 and notes[0].resource_id == str(evs[0].id) and "A1" in notes[0].body   # manager only, not the viewer
    assert evs[0].notified_at is not None and seat.current_status is SeatStatus.EMPTY
    await env.feed("OCCUPIED", 1060.25, 1063.0)
    ev = (await events(env))[0]
    assert not ev.is_open and ev.end_reason == "returned"
    assert ev.ended_at.replace(tzinfo=None) == (BASE + timedelta(seconds=1060.25)).replace(tzinfo=None)  # SQLite is naive
    assert ev.duration_seconds == round((ev.ended_at - ev.confirmed_at).total_seconds()) == 45  # timer from confirmation
    assert await count(env, OccupancyRecord) <= 4        # transitions only, never one row per frame (~250 frames fed)


async def test_uncertain_and_missing_frames_never_create_a_vacancy(env):
    await env.feed("UNCERTAIN", 1000, 1100)
    await env.feed(None, 1100.25, 1200)                  # empty detections (no boxes)
    assert await events(env) == []
    env.clk.t = 1300
    env.engine.tick()
    await env.drain()
    assert await events(env) == []


async def test_camera_disconnect_is_not_empty_and_reconnect_needs_full_verification(env):
    await env.feed("EMPTY", 1000, 1003)
    env.rt.state = "OFFLINE"
    env.clk.t = 1003.5
    env.engine.tick()
    await env.drain()
    assert env.engine.live_state(env.ids["org"])[0]["status"] == "unknown"
    env.rt.state = "LIVE"
    await env.feed("EMPTY", 1010, 1014.75)               # reconnected: only 4.75 s so far
    assert await events(env) == []
    await env.feed("EMPTY", 1015, 1015)
    assert len(await events(env)) == 1


async def test_detection_switched_off_or_detector_down_is_unknown_not_empty(env):
    await env.feed("OCCUPIED", 1000, 1002)
    env.det.on.clear()
    env.clk.t = 1002.5
    env.engine.tick()
    assert env.engine.live_state(env.ids["org"])[0]["status"] == "unknown"
    env.det.on.add(str(env.ids["cam"]))
    env.det.status = "inference error: boom"
    env.engine.tick()
    assert env.engine.live_state(env.ids["org"])[0]["camera_ok"] is False


async def test_long_outage_closes_vacancy_at_last_observation_and_no_duplicate_on_return(env):
    await env.feed("EMPTY", 1000, 1020)
    env.rt.state = "OFFLINE"
    for t in (1021, 1040, 1055):
        env.clk.t = t
        env.engine.tick()
    await env.drain()
    ev = (await events(env))[0]
    assert not ev.is_open and ev.end_reason == "observation_lost" and ev.ended_at.replace(tzinfo=None) == (BASE + timedelta(seconds=1020)).replace(tzinfo=None)
    env.rt.state = "LIVE"
    await env.feed("EMPTY", 1100, 1105)                  # still empty after reconnect: NEW event after a fresh 5 s
    evs = await events(env)
    assert len(evs) == 2 and sum(e.is_open for e in evs) == 1


async def test_quick_return_and_vacate_reopens_same_event_no_second_notification(env):
    await env.feed("EMPTY", 1000, 1010)
    await env.feed("OCCUPIED", 1010.25, 1012.5)
    await env.feed("EMPTY", 1012.75, 1018)
    evs = await events(env)
    assert len(evs) == 1 and evs[0].is_open and evs[0].reopen_count == 1
    assert await count(env, Notification) == 1


# ------------------------------------------------------------------ duplicates
async def test_restart_resumes_open_event_without_duplicate_or_renotification(env):
    await env.feed("EMPTY", 1000, 1030)
    e2 = env.make()                                      # "restart": fresh engine, same database
    await e2.reload()
    assert next(iter(next(iter(e2.cams.values())).seats.values())).event_id is not None
    await env.feed("EMPTY", 1031, 1060, e=e2)
    assert len(await events(env)) == 1 and await count(env, Notification) == 1


async def test_database_blocks_duplicate_open_event_even_if_state_is_lost(env):
    await env.feed("EMPTY", 1000, 1010)
    e2 = env.make()
    e2.cams = env.engine.cams                            # simulate a second engine that missed the open event
    seat = next(iter(next(iter(e2.cams.values())).seats.values()))
    seat.event_id = None
    seat.machine.state, seat.machine.reported = seat.machine.state.UNKNOWN, "unknown"
    await env.feed("EMPTY", 1100, 1106, e=e2)
    assert len(await events(env)) == 1 and e2.stats["duplicates_prevented"] == 1
    assert await count(env, Notification) == 1


# ------------------------------------------------------------------ tenant isolation & independence
async def test_tenant_isolation_and_cross_tenant_mapping_is_ignored(env):
    async with env.maker() as s:
        o2 = Organization(name="B", slug="b")
        s.add(o2)
        await s.flush()
        cam2 = CameraRegistry(organization_id=o2.id, name="c2", host="h2")
        s.add(cam2)
        await s.flush()
        ws2 = Workstation(organization_id=o2.id, name="B desk", camera_id=cam2.id)
        s.add(ws2)
        await s.flush()
        s.add(Seat(workstation_id=ws2.id, organization_id=o2.id, label="B1", roi_x1=.1, roi_y1=.1, roi_x2=.5, roi_y2=.9))
        # hostile/buggy data: org B's seat pointing at org A's camera must never be monitored
        ws3 = Workstation(organization_id=o2.id, name="B->A cam", camera_id=env.ids["cam"])
        s.add(ws3)
        await s.flush()
        s.add(Seat(workstation_id=ws3.id, organization_id=o2.id, label="X", roi_x1=.1, roi_y1=.1, roi_x2=.5, roi_y2=.9))
        await s.commit()
        o2_id, cam2_id = o2.id, cam2.id
    env.det.on.add(str(cam2_id))
    await env.engine.reload()
    labels_a = {x["label"] for x in env.engine.live_state(env.ids["org"])}
    labels_b = {x["label"] for x in env.engine.live_state(o2_id)}
    assert labels_a == {"A1"} and labels_b == {"B1"}
    await env.feed("EMPTY", 1000, 1010)                  # org A's camera goes empty
    evs = await events(env)
    assert len(evs) == 1 and evs[0].organization_id == env.ids["org"]
    assert {x["label"]: x["status"] for x in env.engine.live_state(o2_id)} == {"B1": "unknown"}


async def test_seats_on_one_camera_are_independent(env):
    async with env.maker() as s:
        s.add(Seat(workstation_id=env.ids["ws"], organization_id=env.ids["org"], label="A2", roi_x1=.55, roi_y1=.1, roi_x2=.95, roi_y2=.9))
        await s.commit()
    await env.engine.reload()
    t = 1000.0
    while t <= 1010:
        env.clk.t = t
        env.engine.process(str(env.ids["cam"]), [b("EMPTY"), b("PERSON", box=[0.65, 0.2, 0.85, 0.8])], t, b"x")
        t += 0.25
    await env.drain()
    evs = await events(env)
    assert len(evs) == 1 and evs[0].seat_id == env.ids["seat"]
    st = {x["label"]: x["status"] for x in env.engine.live_state(env.ids["org"])}
    assert st == {"A1": "empty", "A2": "occupied"}


# ------------------------------------------------------------------ policy, removal, DB failure
async def test_org_policy_overrides_confirmation_window(env):
    async with env.maker() as s:
        s.add(OccupancyPolicy(organization_id=env.ids["org"], confirm_seconds=8.0, notify_roles="viewer"))
        await s.commit()
    await env.engine.reload()
    await env.feed("EMPTY", 1000, 1007.75)
    assert await events(env) == []
    await env.feed("EMPTY", 1008, 1008)
    assert len(await events(env)) == 1
    async with env.maker() as s:
        who = (await s.execute(select(User.email).join(Notification, Notification.user_id == User.id))).scalars().all()
    assert who == ["v@a.test"]                           # recipients come from the organization's configuration


async def test_deactivating_a_seat_closes_its_open_vacancy(env):
    await env.feed("EMPTY", 1000, 1010)
    async with env.maker() as s:
        (await s.get(Seat, env.ids["seat"])).is_active = False
        await s.commit()
    await env.engine.reload()
    await env.drain()
    ev = (await events(env))[0]
    assert not ev.is_open and ev.end_reason == "seat_removed"


async def test_db_outage_keeps_state_and_reconcile_repairs(env):
    real = env.engine.sf
    down = {"v": True}

    class Flaky:
        def __call__(self):
            if down["v"]:
                raise ConnectionError("db down")
            return real()
    env.engine.sf = Flaky()
    await env.feed("EMPTY", 1000, 1010)                  # event confirmed in memory, writes fail
    assert await events(env) == []
    seat = next(iter(next(iter(env.engine.cams.values())).seats.values()))
    assert seat.machine.has_open_event and seat.dirty and env.engine.stats["jobs_failed"] >= 1
    down["v"] = False
    await env.engine.reconcile()
    await env.drain()
    evs = await events(env)
    assert len(evs) == 1 and evs[0].is_open and seat.event_id == evs[0].id


async def test_live_state_exposes_verification_timer_camera_reason_and_staleness(env):
    org, key = env.ids["org"], str(env.ids["cam"])

    def seat():
        return env.engine.live_state(org)[0]
    await env.feed("EMPTY", 1000, 1002.0)
    s = seat()
    assert s["state"] == "pending" and s["status"] != "empty" and s["confirm_seconds"] == 5.0
    assert s["pending_for_seconds"] == pytest.approx(2.0, abs=0.01) and s["camera_reason"] == "ok" and s["blind"] is False
    await env.feed("EMPTY", 1002.25, 1005.0)
    s = seat()
    assert s["status"] == "empty" and s["pending_for_seconds"] is None and s["vacant_for_seconds"] == pytest.approx(0.0, abs=0.01)
    env.clk.t = 1009.0                                    # camera fine, but no valid observation for 4 s > stale_seconds
    env.engine.tick()
    s = seat()
    assert s["camera_reason"] == "ok" and s["blind"] is True and s["status"] == "unknown"
    assert s["seconds_since_valid_observation"] == pytest.approx(4.0, abs=0.01) and s["stale_seconds"] == 3.0
    env.rt.state = "OFFLINE"
    assert seat()["camera_reason"] == "camera_offline" and seat()["camera_ok"] is False
    env.rt.state = "LIVE"
    env.det.on.clear()
    assert seat()["camera_reason"] == "detection_off"
    env.det.on.add(key)
    env.det.status = "inference error: x"
    assert seat()["camera_reason"] == "detector_down"
