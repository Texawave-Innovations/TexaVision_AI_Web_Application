"""Phase 6A: notification / analytics database foundations (migration 0006).

Part 1 (SQLite, always runs): constraints, defaults, tenant scoping, permission catalog.
Part 2 (real PostgreSQL, only when TEST_DATABASE_URL_* point at a *_test database): the migration preserves existing
notification rows exactly, the partial unique indexes / foreign keys / CHECKs behave on PostgreSQL, concurrent inserts
cannot duplicate a notification, and tenant data is isolated across separate connections.
"""
import asyncio
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.database import Base
from app.core.exceptions import NotFoundError
from app.core.permissions import ALL_PERMISSIONS, DEFAULT_ROLE_PERMISSIONS
from app.core.tenant import get_scoped, scoped
from app.models import (AlertRule, Notification, NotificationPreference, NotificationTemplate, Organization, Seat, User,
                        Workstation)
from app.models.auth import Role
from app.models.notifications import NotificationChannel, NotificationStatus

BACKEND = Path(__file__).resolve().parent.parent
SYNC = os.getenv("TEST_DATABASE_URL_SYNC", "")
ASYNC = os.getenv("TEST_DATABASE_URL_ASYNC", "")
PG_OK = bool(SYNC and ASYNC and SYNC.rsplit("/", 1)[-1].endswith("_test") and ASYNC.rsplit("/", 1)[-1].endswith("_test"))
needs_pg = pytest.mark.skipif(not PG_OK, reason="set TEST_DATABASE_URL_SYNC/_ASYNC to a PostgreSQL database ending in _test")


# ------------------------------------------------------------------------------------------------ shared helpers
async def seed_tenant(s, tag, *, with_seat=False):
    org = Organization(name=f"Org {tag}", slug=f"org-{tag}")
    s.add(org)
    await s.flush()
    user = User(organization_id=org.id, email=f"u-{tag}@example.com", hashed_password="x", full_name="U", role=Role.MANAGER)
    s.add(user)
    await s.flush()
    out = {"org": org.id, "user": user.id}
    if with_seat:
        ws = Workstation(organization_id=org.id, name="ws")
        s.add(ws)
        await s.flush()
        seat = Seat(workstation_id=ws.id, organization_id=org.id, label="A1")
        s.add(seat)
        await s.flush()
        out.update(ws=ws.id, seat=seat.id)
    return out


def note(t, key=None, channel=NotificationChannel.IN_APP, user=None):
    return Notification(organization_id=t["org"], user_id=user or t["user"], channel=channel, subject="s", body="b",
                        status=NotificationStatus.SENT, dedupe_key=key)


async def expect_integrity_error(maker, obj):
    async with maker() as s:
        s.add(obj)
        with pytest.raises(IntegrityError):
            await s.commit()


# ------------------------------------------------------------------------------------------------ part 1: SQLite
@pytest_asyncio.fixture
async def lite():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(engine.sync_engine, "connect")
    def _fk_on(dbapi_conn, _):  # SQLite ignores foreign keys unless asked
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def test_defaults_for_new_columns_and_tables(lite):
    async with lite() as s:
        t = await seed_tenant(s, "d")
        n, p, r = note(t), NotificationPreference(organization_id=t["org"], user_id=t["user"], event_type="seat_vacant"), \
            AlertRule(organization_id=t["org"], name="r", event_type="seat_vacant")
        s.add_all([n, p, r])
        await s.commit()
        org = await s.get(Organization, t["org"])
        assert org.timezone == "UTC"
        assert (n.attempts, n.next_attempt_at, n.dedupe_key, n.rule_id) == (0, None, None, None)
        assert (p.in_app, p.email) == (True, False)  # e-mail is opt-in
        assert (r.recipient_roles, r.channels, r.cooldown_seconds, r.is_active) == ("company_admin,manager", "in_app", 900, True)


async def test_notification_dedupe_is_a_database_guarantee(lite):
    async with lite() as s:
        t = await seed_tenant(s, "n1")
        t2 = await seed_tenant(s, "n2")
        other_user = User(organization_id=t["org"], email="o@example.com", hashed_password="x", full_name="O", role=Role.MANAGER)
        s.add(other_user)
        await s.flush()
        s.add(note(t, "ev:1"))
        await s.commit()
        ou = other_user.id
    await expect_integrity_error(lite, note(t, "ev:1"))                                   # same org+user+channel+key
    async with lite() as s:                                                              # everything else is allowed
        s.add_all([note(t, "ev:1", channel=NotificationChannel.EMAIL),                  # other channel
                   note(t, "ev:1", user=ou),                                            # other recipient
                   note(t2, "ev:1"),                                                    # other tenant
                   note(t, None), note(t, None)])                                       # legacy rows without a key
        await s.commit()


async def test_only_one_active_template_per_org_event_channel(lite):
    async with lite() as s:
        t = await seed_tenant(s, "t1")
        t2 = await seed_tenant(s, "t2")
        mk = lambda tt, active=True: NotificationTemplate(organization_id=tt["org"], name="x", event_type="seat_vacant",
                                                          channel=NotificationChannel.EMAIL, body="b", is_active=active)
        s.add(mk(t))
        await s.commit()
    await expect_integrity_error(lite, mk(t))
    async with lite() as s:
        s.add_all([mk(t, False), mk(t, False), mk(t2)])  # inactive copies and another tenant's template are fine
        await s.commit()


async def test_preference_unique_per_user_and_event(lite):
    async with lite() as s:
        t = await seed_tenant(s, "p1")
        s.add(NotificationPreference(organization_id=t["org"], user_id=t["user"], event_type="seat_vacant", email=True))
        await s.commit()
    await expect_integrity_error(lite, NotificationPreference(organization_id=t["org"], user_id=t["user"], event_type="seat_vacant"))
    async with lite() as s:
        s.add(NotificationPreference(organization_id=t["org"], user_id=t["user"], event_type="camera_offline"))
        await s.commit()


@pytest.mark.parametrize("kw", [
    dict(event_type="nonsense"),                                                    # unknown trigger
    dict(event_type="seat_vacant_long"),                                            # long vacancy needs a threshold
    dict(event_type="seat_vacant", threshold_seconds=0),                            # threshold range
    dict(event_type="seat_vacant", threshold_seconds=604801),
    dict(event_type="seat_vacant", cooldown_seconds=-1),                            # cooldown range
    dict(event_type="seat_vacant", cooldown_seconds=604801),
])
async def test_alert_rule_check_constraints(lite, kw):
    async with lite() as s:
        t = await seed_tenant(s, "c" + uuid.uuid4().hex[:6])
    await expect_integrity_error(lite, AlertRule(organization_id=t["org"], name="bad", **kw))


async def test_alert_rule_scope_names_and_cascade(lite):
    async with lite() as s:
        t = await seed_tenant(s, "s1", with_seat=True)
        t2 = await seed_tenant(s, "s2")
        s.add(AlertRule(organization_id=t["org"], name="seat rule", event_type="seat_vacant_long", threshold_seconds=900,
                        seat_id=t["seat"]))
        s.add(AlertRule(organization_id=t["org"], name="org wide", event_type="seat_vacant"))
        s.add(AlertRule(organization_id=t2["org"], name="org wide", event_type="seat_vacant"))   # same name, other tenant: fine
        await s.commit()
    # two scopes at once, and a duplicate name inside one organization, are rejected
    await expect_integrity_error(lite, AlertRule(organization_id=t["org"], name="two", event_type="seat_vacant",
                                                 seat_id=t["seat"], workstation_id=t["ws"]))
    await expect_integrity_error(lite, AlertRule(organization_id=t["org"], name="org wide", event_type="seat_vacant"))
    # deleting the scoped seat removes the rule (it must never silently widen to the whole organization)
    async with lite() as s:
        await s.execute(text("DELETE FROM seats WHERE id = :i"), {"i": t["seat"].hex})
        await s.commit()
        names = sorted((await s.execute(select(AlertRule.name).where(AlertRule.organization_id == t["org"]))).scalars())
        assert names == ["org wide"]


async def test_rule_reference_is_nulled_when_the_rule_is_deleted(lite):
    async with lite() as s:
        t = await seed_tenant(s, "r1")
        rule = AlertRule(organization_id=t["org"], name="r", event_type="seat_vacant")
        s.add(rule)
        await s.flush()
        n = note(t, "k")
        n.rule_id = rule.id
        s.add(n)
        await s.commit()
        await s.execute(text("DELETE FROM alert_rules WHERE id = :i"), {"i": rule.id.hex})
        await s.commit()
        await s.refresh(n)
        assert n.rule_id is None and n.dedupe_key == "k"  # the notification survives


async def test_new_tables_are_tenant_scoped(lite):
    async with lite() as s:
        a, b = await seed_tenant(s, "ta"), await seed_tenant(s, "tb")
        rule_a = AlertRule(organization_id=a["org"], name="a", event_type="seat_vacant")
        pref_b = NotificationPreference(organization_id=b["org"], user_id=b["user"], event_type="seat_vacant")
        s.add_all([rule_a, pref_b, note(a, "x"), note(b, "x")])
        await s.commit()
        rule_a_id, pref_b_id = rule_a.id, pref_b.id
    async with lite() as s:
        assert [r.name for r in (await s.execute(scoped(AlertRule, a["org"]))).scalars()] == ["a"]
        assert (await s.execute(scoped(AlertRule, b["org"]))).scalars().all() == []
        assert len((await s.execute(scoped(Notification, a["org"]))).scalars().all()) == 1
        with pytest.raises(NotFoundError):
            await get_scoped(s, AlertRule, b["org"], rule_a_id)                    # another tenant's rule: not found
        with pytest.raises(NotFoundError):
            await get_scoped(s, NotificationPreference, a["org"], pref_b_id)


def test_new_permissions_and_default_role_grants():
    new = {"notifications.manage", "analytics.read", "reports.export"}
    assert new <= set(ALL_PERMISSIONS)
    d = DEFAULT_ROLE_PERMISSIONS
    assert new <= d[Role.COMPANY_ADMIN] and new <= d[Role.SUPER_ADMIN]
    assert new <= d[Role.MANAGER]
    assert d[Role.TEAM_LEAD] & new == {"analytics.read"}                     # team lead: analytics only, no export/manage
    assert not (d[Role.VIEWER] & new) and not (d[Role.EMPLOYEE] & new)


# ------------------------------------------------------------------------------------------------ part 2: PostgreSQL
def _alembic(*args):
    env = {**os.environ, "ALEMBIC_DATABASE_URL": SYNC}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env, capture_output=True, text=True)


@pytest_asyncio.fixture
async def pg():
    r = _alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr
    engine = create_async_engine(ASYNC)
    yield async_sessionmaker(engine, expire_on_commit=False), engine
    await engine.dispose()


_OLD_COLS = "id, organization_id, user_id, channel, subject, body, status, sent_at, read_at, error, resource_type, resource_id"


@needs_pg
async def test_pg_migration_0006_preserves_existing_notifications_exactly():
    """Create real rows at schema 0005, upgrade to 0006, and prove every original value is byte-identical."""
    assert _alembic("upgrade", "head").returncode == 0
    assert _alembic("downgrade", "0005").returncode == 0
    engine = create_async_engine(ASYNC)
    tag = uuid.uuid4().hex[:8]
    org_id, user_id = uuid.uuid4(), uuid.uuid4()
    try:
        async with engine.begin() as c:
            await c.execute(text("INSERT INTO organizations (id, name, slug, is_active, max_cameras, max_users) "
                                 "VALUES (:o, :n, :s, true, 5, 10)"), {"o": org_id, "n": f"Mig {tag}", "s": f"mig-{tag}"})
            await c.execute(text("INSERT INTO users (id, organization_id, email, hashed_password, full_name, role, is_active, "
                                 "is_verified, totp_enabled) VALUES (:u, :o, :e, 'x', 'U', 'MANAGER', true, false, false)"),
                            {"u": user_id, "o": org_id, "e": f"mig-{tag}@example.com"})
            for i, (st, read) in enumerate([("SENT", None), ("SENT", datetime.now(timezone.utc)), ("READ", datetime.now(timezone.utc))]):
                await c.execute(text("INSERT INTO notifications (id, organization_id, user_id, channel, subject, body, status, sent_at, "
                                     "read_at, resource_type, resource_id) VALUES (:i, :o, :u, 'IN_APP', :s, :b, :st, now(), :r, "
                                     "'occupancy_event', :rid)"),
                                {"i": uuid.uuid4(), "o": org_id, "u": user_id, "s": f"Seat vacant: S{i}", "b": f"body {i} ünïcode",
                                 "st": st, "r": read, "rid": str(uuid.uuid4())})
            snap = text(f"SELECT count(*), md5(string_agg(concat_ws('|', {_OLD_COLS}), ';' ORDER BY id)) FROM notifications "
                        "WHERE organization_id = :o")
            before = (await c.execute(snap, {"o": org_id})).one()
        assert before[0] == 3

        r = _alembic("upgrade", "head")
        assert r.returncode == 0, r.stderr

        async with engine.connect() as c:
            after = (await c.execute(snap, {"o": org_id})).one()
            assert tuple(after) == tuple(before), "existing notification rows changed during the migration"
            new_cols = (await c.execute(text("SELECT dedupe_key, attempts, next_attempt_at, rule_id FROM notifications "
                                             "WHERE organization_id = :o"), {"o": org_id})).all()
            assert all(r == (None, 0, None, None) for r in new_cols)             # defaults only, nothing backfilled
            assert (await c.execute(text("SELECT timezone FROM organizations WHERE id = :o"), {"o": org_id})).scalar() == "UTC"
    finally:
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": org_id})  # cascades the test rows only
        await engine.dispose()
        assert _alembic("upgrade", "head").returncode == 0


@needs_pg
async def test_pg_constraints_foreign_keys_and_cascades(pg):
    maker, engine = pg
    tag = uuid.uuid4().hex[:8]
    async with maker() as s:
        t = await seed_tenant(s, tag, with_seat=True)
        rule = AlertRule(organization_id=t["org"], name="seat rule", event_type="seat_vacant_long", threshold_seconds=600, seat_id=t["seat"])
        s.add(rule)
        await s.flush()
        n = note(t, "k1")
        n.rule_id = rule.id
        s.add_all([n, NotificationPreference(organization_id=t["org"], user_id=t["user"], event_type="seat_vacant"),
                   NotificationTemplate(organization_id=t["org"], name="x", event_type="seat_vacant", channel=NotificationChannel.EMAIL, body="b")])
        await s.commit()
        rule_id = rule.id
    try:
        await expect_integrity_error(maker, note(t, "k1"))                                                      # duplicate notification
        await expect_integrity_error(maker, NotificationTemplate(organization_id=t["org"], name="y", event_type="seat_vacant",
                                                                 channel=NotificationChannel.EMAIL, body="b"))  # 2nd active template
        await expect_integrity_error(maker, NotificationPreference(organization_id=t["org"], user_id=t["user"], event_type="seat_vacant"))
        await expect_integrity_error(maker, AlertRule(organization_id=t["org"], name="bad", event_type="seat_vacant_long"))
        await expect_integrity_error(maker, AlertRule(organization_id=t["org"], name="two", event_type="seat_vacant",
                                                      seat_id=t["seat"], workstation_id=t["ws"]))
        await expect_integrity_error(maker, Notification(organization_id=t["org"], user_id=t["user"], channel=NotificationChannel.IN_APP,
                                                         body="b", status=NotificationStatus.SENT, attempts=-1))
        await expect_integrity_error(maker, Notification(organization_id=t["org"], user_id=t["user"], channel=NotificationChannel.IN_APP,
                                                         body="b", status=NotificationStatus.SENT, rule_id=uuid.uuid4()))  # dangling FK
        # deleting the rule keeps the notification and nulls its rule reference
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM alert_rules WHERE id = :i"), {"i": rule_id})
            assert (await c.execute(text("SELECT rule_id FROM notifications WHERE dedupe_key = 'k1' AND organization_id = :o"),
                                    {"o": t["org"]})).scalar() is None
        # a scoped rule disappears with its seat
        async with maker() as s:
            s.add(AlertRule(organization_id=t["org"], name="scoped", event_type="seat_vacant", seat_id=t["seat"]))
            await s.commit()
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM seats WHERE id = :i"), {"i": t["seat"]})
            assert (await c.execute(text("SELECT count(*) FROM alert_rules WHERE name = 'scoped' AND organization_id = :o"),
                                    {"o": t["org"]})).scalar() == 0
        # deleting the user removes their preferences and notifications
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM users WHERE id = :u"), {"u": t["user"]})
            for tbl in ("notification_preferences", "notifications"):
                assert (await c.execute(text(f"SELECT count(*) FROM {tbl} WHERE organization_id = :o"), {"o": t["org"]})).scalar() == 0
    finally:
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": t["org"]})


@needs_pg
async def test_pg_concurrent_inserts_cannot_duplicate_a_notification(pg):
    maker, engine = pg
    async with maker() as s:
        t = await seed_tenant(s, uuid.uuid4().hex[:8])
        await s.commit()

    async def insert():
        async with maker() as s:
            s.add(note(t, "race"))
            try:
                await s.commit()
                return "ok"
            except IntegrityError:
                return "dup"

    try:
        results = await asyncio.gather(*[insert() for _ in range(8)])
        assert results.count("ok") == 1 and results.count("dup") == 7
        async with maker() as s:
            assert len((await s.execute(scoped(Notification, t["org"]))).scalars().all()) == 1
    finally:
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": t["org"]})


@needs_pg
async def test_pg_tenant_isolation_across_separate_connections(pg):
    maker, engine = pg
    async with maker() as s1:
        a, b = await seed_tenant(s1, "a" + uuid.uuid4().hex[:7]), await seed_tenant(s1, "b" + uuid.uuid4().hex[:7])
        rule = AlertRule(organization_id=a["org"], name="only A", event_type="seat_vacant")
        s1.add_all([rule, note(a, "x"), NotificationPreference(organization_id=b["org"], user_id=b["user"], event_type="camera_offline")])
        await s1.commit()
        rule_id = rule.id
    try:
        async with maker() as s2:                                       # a different real connection
            assert [r.name for r in (await s2.execute(scoped(AlertRule, a["org"]))).scalars()] == ["only A"]
            assert (await s2.execute(scoped(AlertRule, b["org"]))).scalars().all() == []
            assert (await s2.execute(scoped(Notification, b["org"]))).scalars().all() == []
            assert (await s2.execute(scoped(NotificationPreference, a["org"]))).scalars().all() == []
            with pytest.raises(NotFoundError):
                await get_scoped(s2, AlertRule, b["org"], rule_id)
    finally:
        async with engine.begin() as c:                                 # org delete cascades only that tenant's new-table rows
            await c.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": a["org"]})
            assert (await c.execute(text("SELECT count(*) FROM notification_preferences WHERE organization_id = :o"), {"o": b["org"]})).scalar() == 1
            await c.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": b["org"]})
