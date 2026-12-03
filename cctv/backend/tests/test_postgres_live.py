"""LIVE PostgreSQL validation. Skipped unless TEST_DATABASE_URL_SYNC / _ASYNC point at a database named *_test.
Results from this file are the only ones that prove PostgreSQL compatibility (other tests use SQLite/mocks)."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import database as dbmod
from app.core.exceptions import NotFoundError
from app.core.tenant import get_scoped, scoped
from app.models import CameraRegistry, Organization

SYNC = os.getenv("TEST_DATABASE_URL_SYNC", "")
ASYNC = os.getenv("TEST_DATABASE_URL_ASYNC", "")
BACKEND = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(
    not (SYNC and ASYNC and SYNC.rsplit("/", 1)[-1].endswith("_test") and ASYNC.rsplit("/", 1)[-1].endswith("_test")),
    reason="set TEST_DATABASE_URL_SYNC/_ASYNC to a PostgreSQL database whose name ends in _test",
)


def _alembic(*args):
    env = {**os.environ, "ALEMBIC_DATABASE_URL": SYNC}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env, capture_output=True, text=True)


def test_alembic_upgrade_downgrade_upgrade_check():
    assert _alembic("downgrade", "base").returncode == 0  # start from a known state (test DB only)
    for args in (("upgrade", "head"), ("downgrade", "base"), ("upgrade", "head"), ("check",)):
        r = _alembic(*args)
        assert r.returncode == 0, r.stderr


@pytest_asyncio.fixture
async def engine():
    assert _alembic("upgrade", "head").returncode == 0
    eng = create_async_engine(ASYNC)
    yield eng
    await eng.dispose()


async def test_server_is_postgres(engine):
    async with engine.connect() as c:
        assert "PostgreSQL" in (await c.execute(text("select version()"))).scalar()


async def test_tenant_isolation_across_separate_connections(engine):
    maker = async_sessionmaker(engine, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]
    async with maker() as s1:
        a, b = Organization(name="A", slug=f"a-{tag}"), Organization(name="B", slug=f"b-{tag}")
        s1.add_all([a, b])
        await s1.flush()
        ca, cb = CameraRegistry(organization_id=a.id, name="A cam"), CameraRegistry(organization_id=b.id, name="B cam")
        s1.add_all([ca, cb])
        await s1.commit()
        a_id, b_id, ca_id, cb_id = a.id, b.id, ca.id, cb.id
    try:
        async with maker() as s2:  # a different real connection
            names = [r.name for r in (await s2.execute(scoped(CameraRegistry, a_id))).scalars()]
            assert names == ["A cam"]
            assert (await get_scoped(s2, CameraRegistry, a_id, ca_id)).id == ca_id
            with pytest.raises(NotFoundError):
                await get_scoped(s2, CameraRegistry, a_id, cb_id)

        async with maker() as s3:  # cascade deletes only the deleted tenant's rows
            await s3.delete(await s3.get(Organization, a_id))
            await s3.commit()
        async with maker() as s4:
            assert await s4.get(CameraRegistry, ca_id) is None
            assert await s4.get(CameraRegistry, cb_id) is not None
    finally:
        async with maker() as s5:
            for oid in (a_id, b_id):
                o = await s5.get(Organization, oid)
                if o:
                    await s5.delete(o)
            await s5.commit()


async def test_pg_enforces_enums_and_fks(engine):
    async with engine.connect() as c:
        with pytest.raises(DBAPIError):
            await c.execute(text("insert into camera_registry (id, organization_id, name, rtsp_port, rtsp_path, onvif_port, protocol, status, is_active, ai_detection_enabled) "
                                 "values (gen_random_uuid(), gen_random_uuid(), 'x', 554, '/', 80, 'NOPE', 'ONLINE', true, false)"))
        await c.rollback()
        with pytest.raises(IntegrityError):
            await c.execute(text("insert into branches (id, organization_id, name, timezone, is_active) values (gen_random_uuid(), gen_random_uuid(), 'x', 'UTC', true)"))
        await c.rollback()


async def test_health_endpoint_against_real_database(monkeypatch):
    eng = create_async_engine(ASYNC)
    monkeypatch.setattr(dbmod, "AsyncSessionLocal", async_sessionmaker(eng, expire_on_commit=False))
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/api/v1/health/db")
    await eng.dispose()
    assert r.status_code == 200 and r.json() == {"status": "ok", "database": "connected"}


async def test_pg_camera_credentials_are_encrypted_and_cascade_with_camera(engine):
    """Phase 4 on real PostgreSQL: camera/credential storage, ORM delete cascade, tenant scoping."""
    from sqlalchemy import select
    from app.core import vault
    from app.models.cameras import CameraCredential, CameraProtocol

    maker = async_sessionmaker(engine, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]
    async with maker() as s:
        a, b = Organization(name="A", slug=f"ca-{tag}"), Organization(name="B", slug=f"cb-{tag}")
        s.add_all([a, b])
        await s.flush()
        cam = CameraRegistry(organization_id=a.id, name="c1", host="cam.example.com", protocol=CameraProtocol.ONVIF,
                             device_type="nvr", channel=3, rtsp_tls=True, stream_url_path="/x?y=1")
        s.add(cam)
        await s.flush()
        s.add(CameraCredential(camera_id=cam.id, username="admin", password_encrypted=vault.encrypt_secret("PgSecret-1")))
        await s.commit()
        a_id, b_id, cam_id = a.id, b.id, cam.id
    async with maker() as s:
        raw = (await s.execute(text("select password_encrypted, password_hash from camera_credentials"))).one()
        assert raw[1] is None and "PgSecret" not in raw[0] and vault.decrypt_secret(raw[0]) == "PgSecret-1"
        got = (await s.execute(select(CameraRegistry).where(CameraRegistry.id == cam_id))).scalar_one()
        assert (got.device_type, got.channel, got.rtsp_tls, got.protocol) == ("nvr", 3, True, CameraProtocol.ONVIF)
        with pytest.raises(NotFoundError):
            await get_scoped(s, CameraRegistry, b_id, cam_id)          # other tenant cannot see it
    async with maker() as s:
        await s.delete(await s.get(CameraRegistry, cam_id))             # ORM delete must cascade, not NULL the FK
        await s.commit()
    async with maker() as s:
        assert (await s.execute(select(CameraCredential).where(CameraCredential.camera_id == cam_id))).first() is None
        for oid in (a_id, b_id):
            await s.delete(await s.get(Organization, oid))
        await s.commit()


@pytest.mark.asyncio
async def test_pg_occupancy_constraints_one_open_event_roi_policy_and_cascade(engine):
    """Phase 5 on real PostgreSQL: duplicate-open-event guard, ROI/policy CHECKs, ORM cascade of seat history."""
    from datetime import datetime, timezone
    from sqlalchemy import select
    from app.models import OccupancyEvent, OccupancyPolicy, OccupancyRecord, Seat, Workstation
    from app.models.occupancy import EventType, SeatStatus

    maker = async_sessionmaker(engine, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]
    now = datetime.now(timezone.utc)
    async with maker() as s:
        org = Organization(name="Occ", slug=f"occ-{tag}")
        s.add(org)
        await s.flush()
        ws = Workstation(organization_id=org.id, name="ws")
        s.add(ws)
        await s.flush()
        seat = Seat(workstation_id=ws.id, organization_id=org.id, label="A1", roi_x1=0.1, roi_y1=0.1, roi_x2=0.5, roi_y2=0.6)
        s.add(seat)
        await s.flush()
        s.add(OccupancyEvent(seat_id=seat.id, organization_id=org.id, event_type=EventType.SEAT_EMPTY_START,
                             started_at=now, confirmed_at=now, is_open=True))
        s.add(OccupancyRecord(seat_id=seat.id, organization_id=org.id, status=SeatStatus.EMPTY, detected_at=now))
        await s.commit()
        org_id, ws_id, seat_id = org.id, ws.id, seat.id

    async def attempt(obj):
        async with maker() as s:
            s.add(obj)
            with pytest.raises(IntegrityError):
                await s.commit()

    # a SECOND open vacancy event for the same seat is impossible at the database level
    await attempt(OccupancyEvent(seat_id=seat_id, organization_id=org_id, event_type=EventType.SEAT_EMPTY_START,
                                 started_at=now, is_open=True))
    # ...but closed history rows for the same seat are fine
    async with maker() as s:
        s.add(OccupancyEvent(seat_id=seat_id, organization_id=org_id, event_type=EventType.SEAT_EMPTY_START,
                             started_at=now, ended_at=now, is_open=False, end_reason="returned"))
        await s.commit()
    # invalid ROI / end_reason / policy are rejected by CHECK constraints
    await attempt(Seat(workstation_id=ws_id, organization_id=org_id, label="bad", roi_x1=0.6, roi_y1=0.1, roi_x2=0.2, roi_y2=0.5))
    await attempt(Seat(workstation_id=ws_id, organization_id=org_id, label="half", roi_x1=0.1))
    await attempt(OccupancyEvent(seat_id=seat_id, organization_id=org_id, event_type=EventType.SEAT_OCCUPIED,
                                 started_at=now, is_open=False, end_reason="nonsense"))
    await attempt(OccupancyPolicy(organization_id=org_id, confirm_seconds=0.1))
    async with maker() as s:
        s.add(OccupancyPolicy(organization_id=org_id))
        await s.commit()
    await attempt(OccupancyPolicy(organization_id=org_id))  # one policy per organization

    async with maker() as s:
        pol = (await s.execute(select(OccupancyPolicy).where(OccupancyPolicy.organization_id == org_id))).scalar_one()
        assert (pol.confirm_seconds, pol.min_observations, pol.notify_roles) == (5.0, 3, "company_admin,manager")
    # ORM delete of a seat must cascade its history (not NULL a NOT NULL FK)
    async with maker() as s:
        await s.delete(await s.get(Seat, seat_id))
        await s.commit()
    async with maker() as s:
        assert (await s.execute(select(OccupancyEvent).where(OccupancyEvent.seat_id == seat_id))).first() is None
        assert (await s.execute(select(OccupancyRecord).where(OccupancyRecord.seat_id == seat_id))).first() is None
        await s.delete(await s.get(Organization, org_id))
        await s.commit()


@pytest.mark.asyncio
async def test_pg_occupancy_engine_lifecycle_and_two_engines_cannot_duplicate_an_event(engine, tmp_path):
    """Phase 5 on real PostgreSQL: full vacancy lifecycle through the engine, timestamptz handling, notifications,
    and two engines racing to open the same vacancy (the partial unique index must let exactly one win)."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import func, select
    from app.models import (Notification, OccupancyEvent, OccupancyRecord, Seat, User, Workstation)
    from app.models.auth import Role
    from app.occupancy.engine import OccupancyEngine
    from .test_occupancy_engine import FakeDetector, FakeRuntime

    maker = async_sessionmaker(engine, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    async with maker() as s:
        org = Organization(name="OccPG", slug=f"occpg-{tag}")
        s.add(org)
        await s.flush()
        cam = CameraRegistry(organization_id=org.id, name="c", host="h.example.com")
        s.add(cam)
        await s.flush()
        ws = Workstation(organization_id=org.id, name="Row", camera_id=cam.id)
        s.add(ws)
        await s.flush()
        seat = Seat(workstation_id=ws.id, organization_id=org.id, label="P1", roi_x1=.1, roi_y1=.1, roi_x2=.5, roi_y2=.9)
        s.add(seat)
        s.add_all([User(organization_id=org.id, email=f"m-{tag}@pg.test", hashed_password="x", full_name="M", role=Role.MANAGER),
                   User(organization_id=org.id, email=f"v-{tag}@pg.test", hashed_password="x", full_name="V", role=Role.VIEWER)])
        await s.commit()
        org_id, cam_id, seat_id = org.id, cam.id, seat.id

    clk = type("C", (), {"t": 1000.0})()
    det, rt = FakeDetector(), FakeRuntime()
    det.on.add(str(cam_id))

    def make():
        e = OccupancyEngine(maker, rt, det, mono=lambda: clk.t, now=lambda: base + timedelta(seconds=clk.t),
                            snapshot_dir=tmp_path / "snaps")
        e.max_attempts, e.retry_delay = 2, 0.0
        return e

    async def drain(e):
        while not e._jobs.empty():
            await e._run_job(e._jobs.get_nowait())

    def frames(e, name, t0, t1):
        t = t0
        while t <= t1 + 1e-9:
            clk.t = t
            e.process(str(cam_id), [{"name": name, "conf": .9, "box": [.2, .2, .4, .8]}], t, b"\xff\xd8x")
            t += .25

    e1 = make()
    await e1.reload()
    frames(e1, "EMPTY", 1000, 1004.75)
    await drain(e1)
    async with maker() as s:
        assert (await s.execute(select(func.count()).select_from(OccupancyEvent).where(OccupancyEvent.organization_id == org_id))).scalar_one() == 0
    frames(e1, "EMPTY", 1005, 1030)
    await drain(e1)
    async with maker() as s:
        ev = (await s.execute(select(OccupancyEvent).where(OccupancyEvent.organization_id == org_id))).scalar_one()
        assert ev.is_open and ev.confirmed_at.tzinfo is not None and ev.snapshot_path
        notes = (await s.execute(select(Notification).where(Notification.organization_id == org_id))).scalars().all()
        assert len(notes) == 1                                           # manager only
    # a second engine that lost its state races to open the same vacancy: DB guard lets exactly one event exist
    e2 = make()
    await e2.reload()                                                    # resumes the open event (no duplicate)
    frames(e2, "EMPTY", 1031, 1060)
    await drain(e2)
    e3 = make()
    e3.cams = e1.cams
    s3 = next(iter(next(iter(e3.cams.values())).seats.values()))
    s3.event_id = None
    s3.machine.state, s3.machine.reported = s3.machine.state.UNKNOWN, "unknown"
    frames(e3, "EMPTY", 2000, 2005)
    await drain(e3)
    async with maker() as s:
        assert (await s.execute(select(func.count()).select_from(OccupancyEvent).where(
            OccupancyEvent.organization_id == org_id, OccupancyEvent.is_open.is_(True)))).scalar_one() == 1
        assert (await s.execute(select(func.count()).select_from(Notification).where(Notification.organization_id == org_id))).scalar_one() == 1
    assert e3.stats["duplicates_prevented"] == 1
    # seat returns -> event closes with duration measured from confirmation
    frames(e1, "OCCUPIED", 2006, 2009)
    await drain(e1)
    async with maker() as s:
        ev = (await s.execute(select(OccupancyEvent).where(OccupancyEvent.organization_id == org_id))).scalar_one()
        assert not ev.is_open and ev.end_reason == "returned" and ev.duration_seconds is not None and ev.duration_seconds > 900
        recs = (await s.execute(select(func.count()).select_from(OccupancyRecord).where(OccupancyRecord.organization_id == org_id))).scalar_one()
        assert recs <= 5                                                 # transitions only
        await s.delete(await s.get(Organization, org_id))
        await s.commit()
