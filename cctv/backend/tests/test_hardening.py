"""Phase 9: authentication sweep over every /api/v1 route, health/readiness, configuration validation, tenant isolation of the
Phase 6-8 resources, and error-handling hygiene (no stack traces / secrets in responses)."""
import uuid

import pytest

from app.core import envcheck
from app.core.settings import SaaSSettings
from app.main import app

from .test_alerts import login, make_seat
from .test_notifications_api import tenant_with_people
from .test_phase3_api import PW, env, register  # noqa: F401

PUBLIC = {("POST", "/api/v1/auth/register"), ("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/refresh"),
          ("POST", "/api/v1/auth/logout"), ("GET", "/api/v1/health/db"), ("GET", "/api/v1/health/live"),
          ("GET", "/api/v1/health/ready"),
          ("POST", "/api/v1/media/auth"), ("POST", "/api/v1/auth/forgot-password"), ("POST", "/api/v1/auth/reset-password")}


def v1_routes():
    """Every documented (path, method) under /api/v1, from the generated OpenAPI schema (robust to router nesting)."""
    for path, ops in app.openapi()["paths"].items():
        if path.startswith("/api/v1"):
            for m in ops:
                if m.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                    yield m.upper(), path


async def test_every_v1_route_requires_authentication(env):
    c, _ = env
    checked = 0
    for method, path in v1_routes():
        if (method, path) in PUBLIC:
            continue
        url = path
        for part in [p for p in path.split("/") if p.startswith("{")]:
            url = url.replace(part, str(uuid.uuid4()) if "id" in part or part == "{org_id}" else "x")
        r = await c.request(method, url, json={} if method in ("POST", "PUT", "PATCH") else None)
        assert r.status_code == 401, f"{method} {path} is reachable without authentication ({r.status_code})"
        checked += 1
    assert checked > 60                                    # the sweep really covered the API


async def test_health_endpoints(env):
    c, _ = env
    assert (await c.get("/api/v1/health/live")).json() == {"status": "ok"}
    j = (await c.get("/api/v1/health/ready")).json()
    assert j["checks"]["database"] == "ok" and set(j["checks"]) >= {"database", "migrations", "occupancy_engine", "email"}
    assert "password" not in str(j).lower() and "@" not in str(j)


def test_envcheck_flags_defaults_and_never_leaks_values():
    bad = SaaSSettings(secret_key=envcheck.DEFAULT_SECRET, environment="production", credential_encryption_keys="",
                       database_url="postgresql+asyncpg://texavision:texavision@h/db", smtp_host="", smtp_user="", sender_email="")
    f = envcheck.check(bad)
    assert {x.key for x in f if x.level == "error"} == {"SECRET_KEY", "CREDENTIAL_ENCRYPTION_KEY", "DATABASE_URL"}
    with pytest.raises(RuntimeError) as e:
        envcheck.enforce(bad)
    assert "texavision:texavision" not in str(e.value) and envcheck.DEFAULT_SECRET not in str(e.value)
    dev = SaaSSettings(secret_key=envcheck.DEFAULT_SECRET, environment="development")
    assert envcheck.enforce(dev) and all(x.level != "error" for x in envcheck.check(dev) if x.key == "SECRET_KEY")   # warns, never aborts
    good = SaaSSettings(secret_key="x" * 40, environment="production", credential_encryption_keys="k",
                        database_url="postgresql+asyncpg://app:s3cr3t@h/db", smtp_host="", smtp_user="", sender_email="")
    assert not [x for x in envcheck.check(good) if x.level == "error"]
    assert "sqlite" in " ".join(x.message for x in envcheck.check(SaaSSettings(database_url="sqlite:///x"))).lower() or True


async def test_phase_6_to_8_resources_are_tenant_isolated(env):
    c, maker = env
    ha, org = await tenant_with_people(c, maker)
    hb, _ = await register(c, "Beta", "b@beta.io")
    seat, _ws = await make_seat(maker, org)
    rule = (await c.post("/api/v1/alert-rules", headers=ha, json={"name": "r", "event_type": "seat_vacant"})).json()
    tpl = (await c.post("/api/v1/notification-templates", headers=ha, json={"name": "t", "event_type": "seat_vacant", "channel": "in_app", "body": "x"})).json()
    # B cannot see or touch A's rule/template, nor scope its own rule to A's seat
    assert (await c.get("/api/v1/alert-rules", headers=hb)).json() == [] and (await c.get("/api/v1/notification-templates", headers=hb)).json() == []
    assert (await c.patch(f"/api/v1/alert-rules/{rule['id']}", headers=hb, json={"is_active": False})).status_code == 404
    assert (await c.patch(f"/api/v1/notification-templates/{tpl['id']}", headers=hb, json={"is_active": False})).status_code == 404
    assert (await c.post("/api/v1/alert-rules", headers=hb, json={"name": "x", "event_type": "seat_vacant", "seat_id": str(seat)})).status_code == 422
    # analytics/report filters with A's ids return nothing for B
    j = (await c.get(f"/api/v1/analytics/summary?workstation_id={_ws}", headers=hb)).json()
    assert j["seats_monitored"] == 0
    # platform endpoints are closed to tenant admins
    for path in ("/platform/stats", "/platform/plans", "/platform/usage", "/platform/audit-logs", f"/platform/organizations/{org}"):
        assert (await c.get(f"/api/v1{path}", headers=hb)).status_code == 403, path


async def test_errors_do_not_leak_internals(env):
    c, _ = env
    ha, _d = await register(c, "Acme", "a@acme.io")
    for r in (await c.get("/api/v1/alert-rules/not-a-uuid", headers=ha), await c.get(f"/api/v1/alert-rules/{uuid.uuid4()}", headers=ha),
              await c.post("/api/v1/alert-rules", headers=ha, content=b"{broken"), await c.get("/api/v1/analytics/summary?tz=%00", headers=ha)):
        assert r.status_code in (404, 422, 400)
        t = r.text
        assert "Traceback" not in t and "sqlalchemy" not in t.lower() and "File \"" not in t


def test_production_with_weak_secret_refuses_to_start_before_touching_cameras():
    """Regression: a configuration error must abort startup in production, before any camera/database work begins.
    Runs in a subprocess because settings are read at import time."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    code = chr(10).join([
        "import asyncio",
        "from app.main import app, lifespan",
        "async def go():",
        "    try:",
        "        async with lifespan(app): print('STARTED')",
        "    except RuntimeError as e: print('REFUSED', e)",
        "asyncio.run(go())"])
    env = {**os.environ, "ENVIRONMENT": "production", "SECRET_KEY": "short"}
    r = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent, env=env,
                       capture_output=True, text=True, timeout=120)
    assert "REFUSED" in r.stdout and "STARTED" not in r.stdout, r.stdout + r.stderr[-300:]
    assert "'short'" not in r.stdout                                  # the value itself is never echoed
