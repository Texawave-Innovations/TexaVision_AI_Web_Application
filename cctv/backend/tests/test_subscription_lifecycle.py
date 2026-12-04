"""Subscription lifecycle: tenant-visible status/usage, renewal (incl. trial conversion), plan-edit propagation, expiry notices.
No payment gateway exists, so nothing here collects money - renewal is an operator action."""
from datetime import timedelta
from datetime import datetime, timezone

from sqlalchemy import select

from app.models import Notification, Organization
from app.models.platform import Subscription, SubscriptionStatus
from app.notifications.subscription_notices import sweep

from .test_phase3_api import env, register  # noqa: F401
from .test_platform_admin import PLAN, root_headers


async def test_tenant_view_renew_propagation_and_expiry_notices(env):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    org = d["organization_id"]
    root = await root_headers(c, maker)
    assert (await c.get("/api/v1/organizations/current/subscription", headers=ha)).json()["has_subscription"] is False
    plan = (await c.post("/api/v1/platform/plans", headers=root, json=PLAN)).json()
    await c.post(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"plan_id": plan["id"], "status": "trial"})
    me = (await c.get("/api/v1/organizations/current/subscription", headers=ha)).json()
    assert me["plan"] == "Starter" and me["status"] == "trial" and me["limits"]["cameras"] == 2 and me["usage"]["users"] == 1
    # editing the plan reaches the existing subscriber
    await c.patch(f"/api/v1/platform/plans/{plan['id']}", headers=root, json={"max_cameras": 9})
    assert (await c.get("/api/v1/organizations/current/subscription", headers=ha)).json()["limits"]["cameras"] == 9
    async with maker() as s:
        assert (await s.get(Organization, __import__("uuid").UUID(org))).max_cameras == 9
    # a tenant cannot renew
    assert (await c.post(f"/api/v1/platform/organizations/{org}/subscription/renew", headers=ha, json={"duration_days": 30})).status_code == 403
    # trial -> active through renewal
    r = await c.post(f"/api/v1/platform/organizations/{org}/subscription/renew", headers=root, json={"duration_days": 30})
    assert r.status_code == 200 and r.json()["status"] == "active" and r.json()["trial_ends_at"] is None
    # force it into the past: expired, blocked, notified once; renewing again restores service
    async with maker() as s:
        sub = (await s.execute(select(Subscription))).scalar_one()
        sub.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        await s.commit()
    assert (await c.get("/api/v1/organizations/current/subscription", headers=ha)).json()["status"] == "expired"
    assert (await c.post("/api/v1/branches", headers=ha, json={"name": "B"})).status_code == 403
    assert await sweep(maker) == 1 and await sweep(maker) == 0                  # idempotent
    notes = (await c.get("/api/v1/notifications", headers=ha)).json()["items"]
    assert any(n["subject"] == "Subscription expired" for n in notes)
    assert (await c.post(f"/api/v1/platform/organizations/{org}/subscription/renew", headers=root, json={"duration_days": 30})).json()["status"] == "active"
    assert (await c.post("/api/v1/branches", headers=ha, json={"name": "B"})).status_code in (201, 409)   # 409 = plan branch limit, not the subscription
    # a cancelled subscription cannot be renewed
    await c.patch(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"status": "cancelled"})
    assert (await c.post(f"/api/v1/platform/organizations/{org}/subscription/renew", headers=root, json={"duration_days": 5})).status_code == 409
