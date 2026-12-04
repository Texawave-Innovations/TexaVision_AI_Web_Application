"""Operations: offline payment ledger (no gateway), request IDs + metrics, log rotation, occupancy-record retention (dry run first)."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app import cli
from app.models import Organization
from app.models.occupancy import OccupancyRecord, SeatStatus

from .test_alerts import make_seat
from .test_phase3_api import PW, env, register  # noqa: F401
from .test_platform_admin import PLAN, root_headers


async def test_payment_ledger_is_offline_only_audited_and_tenant_safe(env):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    hb, _ = await register(c, "Beta", "b@beta.io")
    org = d["organization_id"]
    root = await root_headers(c, maker)
    pay = {"amount": 120.5, "currency": "inr", "method": "bank_transfer", "reference": "UTR-1001", "notes": "Q1"}
    assert (await c.post(f"/api/v1/platform/organizations/{org}/payments", headers=ha, json=pay)).status_code == 403     # tenants cannot record
    assert (await c.post(f"/api/v1/platform/organizations/{org}/payments", headers=root, json=pay)).status_code == 409    # no plan yet
    plan = (await c.post("/api/v1/platform/plans", headers=root, json=PLAN)).json()
    await c.post(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"plan_id": plan["id"], "status": "trial"})
    # gateway-style methods are not accepted: only offline methods can be recorded
    for bad in ({"method": "stripe"}, {"method": "card"}, {"amount": 0}, {"amount": -5}, {"reference": ""}, {"currency": "US"}):
        assert (await c.post(f"/api/v1/platform/organizations/{org}/payments", headers=root, json={**pay, **bad})).status_code == 422, bad
    r = await c.post(f"/api/v1/platform/organizations/{org}/payments", headers=root, json={**pay, "extend_days": 30})
    assert r.status_code == 201 and r.json()["currency"] == "INR" and r.json()["paid_at"] is not None
    assert (await c.post(f"/api/v1/platform/organizations/{org}/payments", headers=root, json={**pay, "reference": "utr-1001"})).status_code == 409   # duplicate
    sub = (await c.get(f"/api/v1/platform/organizations/{org}/subscriptions", headers=root)).json()[0]
    assert sub["status"] == "active" and sub["expires_at"] is not None                 # renewed in the same step
    assert len((await c.get(f"/api/v1/platform/organizations/{org}/payments", headers=root)).json()) == 1
    mine = (await c.get("/api/v1/organizations/current/payments", headers=ha)).json()
    assert len(mine) == 1 and mine[0]["reference"] == "UTR-1001"
    assert (await c.get("/api/v1/organizations/current/payments", headers=hb)).json() == []          # other tenant sees nothing
    assert (await c.get(f"/api/v1/platform/organizations/{org}/payments", headers=hb)).status_code == 403
    logs = (await c.get("/api/v1/platform/audit-logs?action=platform.payment_recorded", headers=root)).json()
    assert logs["total"] == 1


async def test_request_id_and_metrics(env):
    c, maker = env
    r = await c.get("/api/v1/health/live")
    assert len(r.headers["x-request-id"]) >= 8
    assert (await c.get("/api/v1/health/live", headers={"X-Request-ID": "abc-12345-trace"})).headers["x-request-id"] == "abc-12345-trace"
    evil = (await c.get("/api/v1/health/live", headers={"X-Request-ID": "bad id\r\nX-Injected: 1"}))
    assert "x-injected" not in evil.headers and evil.headers["x-request-id"] != "bad id"          # unsafe ids are replaced
    ha, _ = await register(c, "Acme", "a@acme.io")
    root = await root_headers(c, maker)
    assert (await c.get("/api/v1/platform/metrics", headers=ha)).status_code == 403
    assert (await c.get("/api/v1/platform/metrics")).status_code == 401
    m = await c.get("/api/v1/platform/metrics", headers=root)
    assert m.status_code == 200 and "texavision_http_requests_total" in m.text and "texavision_organizations_total" in m.text
    assert "password" not in m.text.lower() and "@" not in m.text


def test_log_file_is_rotated(tmp_path):
    from logging.handlers import RotatingFileHandler

    from app.logging_setup import setup_logging
    root = logging.getLogger()
    saved = list(root.handlers), root.level
    try:
        setup_logging("INFO", tmp_path)
        assert any(isinstance(h, RotatingFileHandler) and h.maxBytes == 10_000_000 and h.backupCount == 5 for h in root.handlers)
        logging.getLogger("t").info("hello")
    finally:
        for h in list(root.handlers):
            h.close()
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])


async def test_occupancy_retention_is_dry_run_by_default_and_touches_only_old_records(env, monkeypatch):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    import uuid
    org = uuid.UUID(d["organization_id"])
    seat, _ = await make_seat(maker, org)
    now = datetime.now(timezone.utc)
    async with maker() as s:
        for days in (400, 500, 10):
            s.add(OccupancyRecord(seat_id=seat, organization_id=org, status=SeatStatus.OCCUPIED, detected_at=now - timedelta(days=days)))
        await s.commit()
    monkeypatch.setattr(cli, "AsyncSessionLocal", maker)

    async def count():
        async with maker() as s:
            return (await s.execute(select(func.count()).select_from(OccupancyRecord))).scalar_one()
    assert "Refused" in await cli.purge_occupancy_records(7, True) and await count() == 3          # minimum 30 days
    assert "Dry run: 2" in await cli.purge_occupancy_records(365) and await count() == 3          # nothing deleted without --execute
    assert "Deleted 2" in await cli.purge_occupancy_records(365, True, batch=1) and await count() == 1   # only the old ones, batched
    async with maker() as s:
        assert (await s.execute(select(func.count()).select_from(Organization))).scalar_one() == 1    # other data untouched
