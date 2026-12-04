"""Phase 8: Super Admin plans, subscriptions, usage enforcement, suspend/reactivate, platform stats/audit, org timezone."""
import uuid
from datetime import datetime, timedelta, timezone

from app.core.security import hash_password
from app.models import Organization, User
from app.models.auth import Role
from app.models.platform import Subscription, SubscriptionStatus

from .test_alerts import login
from .test_phase3_api import PW, env, make_user, register  # noqa: F401

PLAN = {"name": "Starter", "tier": "starter", "max_cameras": 2, "max_users": 3, "max_branches": 1,
        "price_monthly": 10, "price_annual": 100, "features": ["occupancy", "alerts"], "trial_days": 7}


async def root_headers(c, maker):
    async with maker() as s:
        s.add(User(email="root@platform.io", hashed_password=hash_password(PW), full_name="Root", role=Role.SUPER_ADMIN))
        await s.commit()
    return await login(c, "root@platform.io")


async def test_plans_crud_and_permissions(env):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    root = await root_headers(c, maker)
    assert (await c.get("/api/v1/platform/plans", headers=ha)).status_code == 403        # tenant admin is not Super Admin
    assert (await c.post("/api/v1/platform/plans", headers=ha, json=PLAN)).status_code == 403
    assert (await c.get("/api/v1/platform/plans")).status_code == 401
    r = await c.post("/api/v1/platform/plans", headers=root, json=PLAN)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["features"] == ["occupancy", "alerts"] and p["price_monthly"] == 10 and p["subscribers"] == 0
    assert (await c.post("/api/v1/platform/plans", headers=root, json={**PLAN, "name": "starter"})).status_code == 409   # case-insensitive
    for bad in ({"max_users": 0}, {"tier": "gold"}, {"price_monthly": -1}, {"name": "  "}, {"max_branches": 0}):
        assert (await c.post("/api/v1/platform/plans", headers=root, json={**PLAN, "name": "X", **bad})).status_code == 422, bad
    u = await c.patch(f"/api/v1/platform/plans/{p['id']}", headers=root, json={"max_cameras": 5, "features": ["a"], "is_active": True})
    assert u.json()["max_cameras"] == 5 and u.json()["features"] == ["a"]
    assert (await c.patch(f"/api/v1/platform/plans/{uuid.uuid4()}", headers=root, json={"max_cameras": 1})).status_code == 404
    assert len((await c.get("/api/v1/platform/plans", headers=root)).json()) == 1


async def test_assign_subscription_syncs_limits_enforces_and_keeps_history(env):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    org = d["organization_id"]
    root = await root_headers(c, maker)
    plan = (await c.post("/api/v1/platform/plans", headers=root, json=PLAN)).json()
    assert (await c.post(f"/api/v1/platform/organizations/{org}/subscription", headers=ha, json={"plan_id": plan["id"]})).status_code == 403
    r = await c.post(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"plan_id": plan["id"], "status": "active", "duration_days": 30})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "active" and r.json()["expires_at"] is not None and r.json()["plan_name"] == "Starter"
    det = (await c.get(f"/api/v1/platform/organizations/{org}", headers=root)).json()
    assert det["usage"]["users"] == {"used": 1, "limit": 3} and det["usage"]["cameras"]["limit"] == 2 and det["usage"]["branches"] == {"used": 0, "limit": 1}
    assert (await c.get("/api/v1/organizations/current", headers=ha)).json()["max_users"] == 3        # limits copied to the org
    # user limit (3) enforced by the existing check
    await make_user(c, ha, "u2@acme.io", "manager")
    await make_user(c, ha, "u3@acme.io", "viewer")
    assert (await c.post("/api/v1/users", headers=ha, json={"email": "u4@acme.io", "password": PW, "full_name": "x", "role": "viewer"})).status_code == 403
    # branch limit (1) enforced
    assert (await c.post("/api/v1/branches", headers=ha, json={"name": "HQ"})).status_code == 201
    assert (await c.post("/api/v1/branches", headers=ha, json={"name": "Second"})).status_code == 409
    # re-assigning keeps history; the previous one becomes cancelled
    plan2 = (await c.post("/api/v1/platform/plans", headers=root, json={**PLAN, "name": "Pro", "max_users": 50, "max_branches": 9})).json()
    assert (await c.post(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"plan_id": plan2["id"], "status": "trial"})).status_code == 201
    hist = (await c.get(f"/api/v1/platform/organizations/{org}/subscriptions", headers=root)).json()
    assert [h["plan_name"] for h in hist] == ["Pro", "Starter"] and [h["status"] for h in hist] == ["trial", "cancelled"]
    assert (await c.post("/api/v1/branches", headers=ha, json={"name": "Second"})).status_code == 201           # new plan allows more
    # cannot move to a plan the org already exceeds
    tiny = (await c.post("/api/v1/platform/plans", headers=root, json={**PLAN, "name": "Tiny", "max_users": 1})).json()
    assert (await c.post(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"plan_id": tiny["id"]})).status_code == 409
    # inactive plan cannot be assigned
    await c.patch(f"/api/v1/platform/plans/{tiny['id']}", headers=root, json={"is_active": False})
    assert (await c.post(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"plan_id": tiny["id"]})).status_code == 422


async def test_expired_or_suspended_subscription_blocks_creation(env):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    org = d["organization_id"]
    root = await root_headers(c, maker)
    plan = (await c.post("/api/v1/platform/plans", headers=root, json={**PLAN, "max_users": 50, "max_branches": 5})).json()
    await c.post(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"plan_id": plan["id"], "status": "active"})
    assert (await c.post("/api/v1/branches", headers=ha, json={"name": "HQ"})).status_code == 201
    r = await c.patch(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"status": "suspended", "notes": "unpaid"})
    assert r.json()["status"] == "suspended"
    assert (await c.post("/api/v1/branches", headers=ha, json={"name": "B2"})).status_code == 403
    assert (await c.post("/api/v1/users", headers=ha, json={"email": "n@acme.io", "password": PW, "full_name": "x", "role": "viewer"})).status_code == 403
    assert (await c.get("/api/v1/branches", headers=ha)).status_code == 200                       # reading keeps working
    # an active subscription whose expiry passed is reported and treated as expired
    await c.patch(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"status": "active"})
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    r = await c.patch(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"expires_at": past})
    assert r.json()["status"] == "expired" and r.json()["stored_status"] == "active"
    assert (await c.post("/api/v1/branches", headers=ha, json={"name": "B3"})).status_code == 403
    # renewing works
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    assert (await c.patch(f"/api/v1/platform/organizations/{org}/subscription", headers=root, json={"expires_at": future})).json()["status"] == "active"
    assert (await c.post("/api/v1/branches", headers=ha, json={"name": "B3"})).status_code == 201
    assert (await c.patch(f"/api/v1/platform/organizations/{uuid.uuid4()}/subscription", headers=root, json={"status": "active"})).status_code == 404


async def test_suspend_reactivate_stats_audit_and_usage(env):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    await register(c, "Beta", "b@beta.io")
    org = d["organization_id"]
    root = await root_headers(c, maker)
    assert (await c.post(f"/api/v1/platform/organizations/{org}/suspend", headers=ha, json={"reason": "no"})).status_code == 403
    assert (await c.post(f"/api/v1/platform/organizations/{org}/suspend", headers=root, json={"reason": "x"})).status_code == 422   # reason too short
    r = await c.post(f"/api/v1/platform/organizations/{org}/suspend", headers=root, json={"reason": "Non-payment"})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert (await c.get("/api/v1/auth/me", headers=ha)).status_code == 403                      # members are locked out immediately
    assert (await c.post("/api/v1/auth/login", json={"email": "a@acme.io", "password": PW})).status_code == 403
    st = (await c.get("/api/v1/platform/stats", headers=root)).json()
    assert st["organizations"] == {"total": 2, "active": 1, "suspended": 1} and st["payment_gateway"] == "pending"
    assert st["organizations_without_subscription"] == 2 and st["users"] == 2
    r = await c.post(f"/api/v1/platform/organizations/{org}/reactivate", headers=root)
    assert r.json()["is_active"] is True and (await c.get("/api/v1/auth/me", headers=ha)).status_code == 200
    logs = (await c.get(f"/api/v1/platform/audit-logs?org_id={org}&action=platform.", headers=root)).json()
    assert {x["action"] for x in logs["items"]} == {"platform.organization_reactivate", "platform.organization_suspend"}   # (same-second ties: order not asserted)
    assert any("Non-payment" in (x["detail"] or "") for x in logs["items"])
    assert (await c.get("/api/v1/platform/audit-logs", headers=ha)).status_code == 403
    u = (await c.get("/api/v1/platform/usage", headers=root)).json()
    assert u["total"] == 2 and {i["name"] for i in u["items"]} == {"Acme", "Beta"} and u["items"][0]["users"] == 1
    assert (await c.get(f"/api/v1/platform/organizations/{uuid.uuid4()}", headers=root)).status_code == 404


async def test_org_timezone_editable_and_validated(env):
    c, _ = env
    ha, _d = await register(c, "Acme", "a@acme.io")
    assert (await c.get("/api/v1/organizations/current", headers=ha)).json()["timezone"] == "UTC"
    r = await c.patch("/api/v1/organizations/current", headers=ha, json={"timezone": "Asia/Kolkata"})
    assert r.status_code == 200 and r.json()["timezone"] == "Asia/Kolkata"
    assert (await c.patch("/api/v1/organizations/current", headers=ha, json={"timezone": "Mars/Base"})).status_code == 422
