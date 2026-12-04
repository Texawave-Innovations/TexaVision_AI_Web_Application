"""Phase 6E/6F: analytics maths, endpoints, timezones, tenant isolation, CSV/PDF exports."""
import csv
import io
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.analytics import compute as C
from app.analytics.export import safe_cell, to_csv, to_pdf
from app.models.occupancy import EventType, OccupancyEvent, OccupancyRecord, SeatStatus

from .test_alerts import login, make_seat
from .test_notifications_api import tenant_with_people
from .test_phase3_api import PW, env, register  # noqa: F401

U = timezone.utc
D0 = datetime(2026, 3, 2, 0, 0, tzinfo=U)         # a Monday


def h(n):
    return D0 + timedelta(hours=n)


# ------------------------------------------------------------------------------------------------ pure maths
def test_intervals_and_utilization_exclude_unknown():
    iv = C.seat_intervals("unknown", [(h(2), "occupied"), (h(6), "empty"), (h(8), "unknown")], h(0), h(10))
    tot = C.clip(iv, h(0), h(10))
    assert tot == {"occupied": 4 * 3600, "empty": 2 * 3600, "unknown": 4 * 3600}
    assert C.utilization(tot) == 66.7                      # 4 / (4 + 2): unknown time is not "vacant"
    assert C.utilization({"occupied": 0, "empty": 0, "unknown": 5}) is None


def test_initial_state_and_clipping():
    iv = C.seat_intervals("occupied", [(h(5), "empty")], h(4), h(6))
    assert C.clip(iv, h(4), h(6)) == {"occupied": 3600, "empty": 3600, "unknown": 0}
    assert C.clip(iv, h(4), h(4) ) == {"occupied": 0, "empty": 0, "unknown": 0}
    assert C.seat_intervals(None, [], h(0), h(1)) == [(h(0), h(1), "unknown")]       # no data is unknown, not empty


def test_buckets_daily_weekly_monthly_and_dst():
    tz = C.get_tz("UTC")
    s, e = C.local_range(date(2026, 3, 2), date(2026, 3, 15), tz)
    assert [b.label for b in C.buckets(s, e, "weekly", tz)] == ["2026-03-02 (week)", "2026-03-09 (week)"]
    assert len(C.buckets(s, e, "daily", tz)) == 14
    s, e = C.local_range(date(2026, 1, 20), date(2026, 3, 10), tz)
    assert [b.label for b in C.buckets(s, e, "monthly", tz)] == ["2026-01", "2026-02", "2026-03"]
    ny = C.get_tz("America/New_York")                       # DST starts 2026-03-08: that local day is 23 hours long
    s, e = C.local_range(date(2026, 3, 8), date(2026, 3, 8), ny)
    assert (e - s) == timedelta(hours=23)
    with pytest.raises(ValueError):
        C.get_tz("Mars/Base")
    with pytest.raises(ValueError):
        C.local_range(date(2025, 1, 1), date(2026, 3, 1), tz)       # > 366 days
    with pytest.raises(ValueError):
        C.local_range(date(2026, 3, 2), date(2026, 3, 1), tz)


def test_vacancy_stats_open_and_closed():
    ev = [(h(1), h(2), 3600), (h(9), None, None)]
    st = C.vacancy_stats(ev, h(0), h(12), now=h(11))
    assert st == {"vacancy_events": 2, "vacant_seconds": 3600 + 2 * 3600, "longest_vacancy_seconds": 7200, "avg_vacancy_seconds": 5400}
    assert C.vacancy_stats([(h(20), None, None)], h(0), h(12), now=h(11))["vacancy_events"] == 0


def test_csv_formula_injection_and_pdf_valid():
    assert safe_cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and safe_cell("@x") == "'@x" and safe_cell(5) == "5" and safe_cell(None) == ""
    raw = to_csv([("a", "A"), ("b", "B")], [{"a": "=1+1", "b": "ünï"}])
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert rows == [["A", "B"], ["'=1+1", "ünï"]]
    pdf = to_pdf("T <b>", "sub", [("a", "A")], [{"a": "<script>"}] * 3)
    assert pdf.startswith(b"%PDF") and len(pdf) > 1000
    assert to_pdf("Empty", "s", [("a", "A")], []).startswith(b"%PDF")


# ------------------------------------------------------------------------------------------------ API
async def seed_day(maker, org, seat):
    """02 Mar 2026 UTC: unknown 0-2, occupied 2-6, empty 6-8 (one 2 h vacancy), occupied 8-10."""
    async with maker() as s:
        for t, st in ((2, SeatStatus.OCCUPIED), (6, SeatStatus.EMPTY), (8, SeatStatus.OCCUPIED)):
            s.add(OccupancyRecord(seat_id=seat, organization_id=org, status=st, detected_at=h(t)))
        s.add(OccupancyEvent(organization_id=org, seat_id=seat, event_type=EventType.SEAT_EMPTY_START, started_at=h(6),
                             confirmed_at=h(6), ended_at=h(8), duration_seconds=7200, is_open=False))
        await s.commit()


async def test_analytics_endpoints_values_permissions_and_isolation(env):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    seat, ws = await make_seat(maker, org)
    await seed_day(maker, org, seat)
    q = "from=2026-03-02&to=2026-03-02&tz=UTC"
    r = await c.get(f"/api/v1/analytics/summary?{q}", headers=ha)
    assert r.status_code == 200, r.text
    j = r.json()
    # now >> 2026-03-02, so the full day is considered; seat unknown after 10:00 (last record = occupied persists to day end)
    assert j["seats_monitored"] == 1 and j["vacancy_events"] == 1 and j["longest_vacancy_seconds"] == 7200
    assert j["empty_seconds"] == 7200 and j["unknown_seconds"] == 7200 and j["occupied_seconds"] == 20 * 3600
    assert j["utilization_pct"] == 90.9 and j["timezone"] == "UTC"
    s = (await c.get(f"/api/v1/analytics/seats?{q}", headers=ha)).json()["items"]
    assert len(s) == 1 and s[0]["seat"] == "A1" and s[0]["utilization_pct"] == 90.9
    w = (await c.get(f"/api/v1/analytics/workstations?{q}", headers=ha)).json()["items"]
    assert w[0]["seats"] == 1 and w[0]["vacancy_events"] == 1
    cm = (await c.get(f"/api/v1/analytics/cameras?{q}", headers=ha)).json()["items"]
    assert cm[0]["camera"] == "(no camera)"
    ts = (await c.get(f"/api/v1/analytics/timeseries?period=daily&from=2026-03-01&to=2026-03-03&tz=UTC", headers=ha)).json()["items"]
    assert [x["bucket"] for x in ts] == ["2026-03-01", "2026-03-02", "2026-03-03"]
    assert ts[0]["utilization_pct"] is None and ts[1]["utilization_pct"] == 90.9          # no data day => null, not 0 %
    # timezone override changes the bucket boundaries: 02 Mar in Tokyo = 01 Mar 15:00Z .. 02 Mar 15:00Z
    tk = (await c.get("/api/v1/analytics/summary?from=2026-03-02&to=2026-03-02&tz=Asia/Tokyo", headers=ha)).json()
    assert tk["timezone"] == "Asia/Tokyo" and tk["empty_seconds"] == 7200
    # validation
    for bad in ("tz=Nope/Zone", "from=2026-03-05&to=2026-03-01", "from=2020-01-01&to=2026-01-01", "from=garbage"):
        assert (await c.get(f"/api/v1/analytics/summary?{bad}", headers=ha)).status_code in (400, 422), bad
    assert (await c.get("/api/v1/analytics/summary?workstation_id=" + str(uuid.uuid4()), headers=ha)).json()["seats_monitored"] == 0
    # permissions: team_lead reads analytics but cannot export; employee neither
    lead, emp = await login(c, "lead@acme.io"), await login(c, "emp@acme.io")
    assert (await c.get(f"/api/v1/analytics/summary?{q}", headers=lead)).status_code == 200
    assert (await c.get(f"/api/v1/analytics/summary?{q}", headers=emp)).status_code == 403
    assert (await c.get(f"/api/v1/reports/export?report=seats&{q}", headers=lead)).status_code == 403
    assert (await c.get(f"/api/v1/analytics/summary?{q}")).status_code == 401
    # another tenant sees nothing of this data
    hb, _ = await register(c, "Beta", "b@beta.io")
    jb = (await c.get(f"/api/v1/analytics/summary?{q}", headers=hb)).json()
    assert jb["seats_monitored"] == 0 and jb["vacancy_events"] == 0 and jb["utilization_pct"] is None
    assert (await c.get(f"/api/v1/analytics/seats?{q}", headers=hb)).json()["items"] == []


async def test_reports_csv_pdf_and_audit(env):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    seat, _ = await make_seat(maker, org, label="=EVIL()")
    await seed_day(maker, org, seat)
    q = "from=2026-03-02&to=2026-03-02&tz=UTC"
    r = await c.get(f"/api/v1/reports/export?report=seats&format=csv&{q}", headers=ha)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][:2] == ["Workstation", "Seat"] and rows[1][1] == "'=EVIL()" and rows[1][2] == "90.9"
    r = await c.get(f"/api/v1/reports/export?report=vacancy_events&format=pdf&{q}", headers=ha)
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and r.headers["content-type"] == "application/pdf"
    assert (await c.get(f"/api/v1/reports/export?report=bogus&{q}", headers=ha)).status_code == 422
    assert (await c.get(f"/api/v1/reports/export?report=timeseries&period=weekly&{q}", headers=ha)).status_code == 200
    log = (await c.get("/api/v1/audit-logs?limit=50", headers=ha)).json() if False else None
    from sqlalchemy import select
    from app.models import AuditLog
    async with maker() as s:
        acts = [a.action for a in (await s.execute(select(AuditLog))).scalars()]
    assert acts.count("report.export") == 3
