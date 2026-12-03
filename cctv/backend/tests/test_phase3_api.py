"""Phase 3 API tests. Backed by in-memory SQLite (NOT proof of PostgreSQL behaviour)."""
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.database import Base, get_db
from app.core.ratelimit import login_limiter
from app.core.security import hash_password
from app.main import app
from app.models import AuditLog, Organization, Role, User

PW = "Correct-Horse-9"


@pytest_asyncio.fixture
async def env():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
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
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c, maker
    app.dependency_overrides.clear()
    await engine.dispose()


async def register(c, company, email, slug=None):
    body = {"company_name": company, "full_name": "Admin", "email": email, "password": PW}
    if slug:
        body["slug"] = slug
    r = await c.post("/api/v1/auth/register", json=body)
    assert r.status_code == 201, r.text
    d = r.json()
    return {"Authorization": f"Bearer {d['access_token']}"}, d


async def make_user(c, admin, email, role):
    r = await c.post("/api/v1/users", headers=admin, json={"email": email, "password": PW, "full_name": email, "role": role})
    assert r.status_code == 201, r.text
    lr = await c.post("/api/v1/auth/login", json={"email": email, "password": PW})
    return {"Authorization": f"Bearer {lr.json()['access_token']}"}


async def test_register_login_me_and_secrets_not_leaked(env):
    c, _ = env
    h, d = await register(c, "Acme Corp", "Boss@Acme.io")
    assert d["user"]["role"] == "company_admin" and "hashed_password" not in str(d)
    me = (await c.get("/api/v1/auth/me", headers=h)).json()
    assert me["organization_name"] == "Acme Corp" and "roles.manage" in me["permissions"]
    assert (await c.post("/api/v1/auth/register", json={"company_name": "Other", "full_name": "x", "email": "boss@acme.io", "password": PW})).status_code == 409
    assert (await c.post("/api/v1/auth/login", json={"email": "boss@acme.io", "password": PW})).status_code == 200
    assert (await c.post("/api/v1/auth/login", json={"email": "boss@acme.io", "password": "nope"})).status_code == 401
    assert (await c.get("/api/v1/auth/me")).status_code == 401


async def test_weak_password_rejected(env):
    c, _ = env
    r = await c.post("/api/v1/auth/register", json={"company_name": "X Co", "full_name": "x", "email": "a@b.io", "password": "short"})
    assert r.status_code == 422


async def test_login_throttle(env):
    c, _ = env
    await register(c, "T Co", "t@t.io")
    codes = [(await c.post("/api/v1/auth/login", json={"email": "t@t.io", "password": "bad"})).status_code for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


async def test_refresh_rotation_and_reuse_detection(env):
    c, _ = env
    _, d = await register(c, "R Co", "r@r.io")
    r1 = d["refresh_token"]
    new = (await c.post("/api/v1/auth/refresh", json={"refresh_token": r1})).json()
    assert new["refresh_token"] != r1
    assert (await c.post("/api/v1/auth/refresh", json={"refresh_token": r1})).status_code == 401  # reuse
    assert (await c.post("/api/v1/auth/refresh", json={"refresh_token": new["refresh_token"]})).status_code == 401  # family revoked
    assert (await c.post("/api/v1/auth/refresh", json={"refresh_token": d["access_token"]})).status_code == 401  # wrong type


async def test_logout_revokes_refresh(env):
    c, _ = env
    _, d = await register(c, "L Co", "l@l.io")
    assert (await c.post("/api/v1/auth/logout", json={"refresh_token": d["refresh_token"]})).status_code == 204
    assert (await c.post("/api/v1/auth/refresh", json={"refresh_token": d["refresh_token"]})).status_code == 401


async def test_tenant_isolation_across_organizations(env):
    c, _ = env
    ha, da = await register(c, "Org A", "a@a.io")
    hb, db_ = await register(c, "Org B", "b@b.io")
    emp_b = (await c.post("/api/v1/employees", headers=hb, json={"employee_code": "E1", "full_name": "Bee"})).json()
    dept_b = (await c.post("/api/v1/departments", headers=hb, json={"name": "B Dept"})).json()
    await c.post("/api/v1/employees", headers=ha, json={"employee_code": "E1", "full_name": "Aye"})  # same code, other tenant OK

    assert [e["full_name"] for e in (await c.get("/api/v1/employees", headers=ha)).json()["items"]] == ["Aye"]
    assert (await c.get(f"/api/v1/employees/{emp_b['id']}", headers=ha)).status_code == 404
    assert (await c.patch(f"/api/v1/employees/{emp_b['id']}", headers=ha, json={"full_name": "x"})).status_code == 404
    assert (await c.delete(f"/api/v1/employees/{emp_b['id']}", headers=ha)).status_code == 404
    assert (await c.post("/api/v1/employees", headers=ha, json={"employee_code": "E2", "full_name": "x", "department_id": dept_b["id"]})).status_code == 422
    assert (await c.get(f"/api/v1/departments/{dept_b['id']}", headers=ha)).status_code == 404
    assert (await c.get("/api/v1/employees", headers=ha, params={"org_id": db_["organization_id"]})).status_code == 403
    assert (await c.get("/api/v1/users", headers=ha)).json()["total"] == 1
    assert (await c.get("/api/v1/organizations/current", headers=ha)).json()["name"] == "Org A"


async def test_rbac_and_permission_overrides(env):
    c, _ = env
    admin, _d = await register(c, "Perm Co", "admin@p.io")
    emp = await make_user(c, admin, "emp@p.io", "employee")
    mgr = await make_user(c, admin, "mgr@p.io", "manager")
    assert (await c.get("/api/v1/organizations/current", headers=emp)).status_code == 200
    assert (await c.post("/api/v1/employees", headers=emp, json={"employee_code": "1", "full_name": "x"})).status_code == 403
    assert (await c.post("/api/v1/employees", headers=mgr, json={"employee_code": "1", "full_name": "x"})).status_code == 201
    assert (await c.get("/api/v1/audit-logs", headers=mgr)).status_code == 403
    assert (await c.put("/api/v1/roles/employee/permissions", headers=emp, json={"permissions": ["org.read"]})).status_code == 403

    r = await c.put("/api/v1/roles/employee/permissions", headers=admin, json={"permissions": ["org.read", "employees.manage"]})
    assert r.status_code == 200
    assert (await c.post("/api/v1/employees", headers=emp, json={"employee_code": "2", "full_name": "y"})).status_code == 201
    roles = {x["role"]: x for x in (await c.get("/api/v1/roles", headers=admin)).json()}
    assert "employees.manage" in roles["employee"]["permissions"] and roles["company_admin"]["locked"]
    assert (await c.put("/api/v1/roles/company_admin/permissions", headers=admin, json={"permissions": []})).status_code == 422
    assert (await c.put("/api/v1/roles/employee/permissions", headers=admin, json={"permissions": ["bogus"]})).status_code == 422


async def test_delegated_role_manager_cannot_escalate(env):
    c, _ = env
    admin, _d = await register(c, "Esc Co", "admin@e.io")
    mgr = await make_user(c, admin, "mgr@e.io", "manager")
    await c.put("/api/v1/roles/manager/permissions", headers=admin,
                json={"permissions": ["org.read", "users.read", "roles.manage"]})
    r = await c.put("/api/v1/roles/employee/permissions", headers=mgr, json={"permissions": ["audit.read"]})
    assert r.status_code == 403


async def test_user_management_guards(env):
    c, _ = env
    admin, d = await register(c, "G Co", "admin@g.io")
    admin_id = d["user"]["id"]
    assert (await c.patch(f"/api/v1/users/{admin_id}", headers=admin, json={"is_active": False})).status_code == 422
    assert (await c.patch(f"/api/v1/users/{admin_id}", headers=admin, json={"role": "manager"})).status_code == 422
    assert (await c.post("/api/v1/users", headers=admin, json={"email": "x@g.io", "password": PW, "full_name": "x", "role": "super_admin"})).status_code == 403
    assert (await c.post("/api/v1/users", headers=admin, json={"email": "admin@g.io", "password": PW, "full_name": "x"})).status_code == 409
    u = (await c.post("/api/v1/users", headers=admin, json={"email": "u@g.io", "password": PW, "full_name": "U"})).json()
    assert (await c.patch(f"/api/v1/users/{u['id']}", headers=admin, json={"is_active": False})).json()["is_active"] is False
    assert (await c.post("/api/v1/auth/login", json={"email": "u@g.io", "password": PW})).status_code == 401  # deactivated


async def test_user_limit_enforced(env):
    c, maker = env
    admin, d = await register(c, "Lim Co", "admin@l.io")
    async with maker() as s:
        org = await s.get(Organization, __import__("uuid").UUID(d["organization_id"]))
        org.max_users = 1
        await s.commit()
    r = await c.post("/api/v1/users", headers=admin, json={"email": "n@l.io", "password": PW, "full_name": "N"})
    assert r.status_code == 403 and "limit" in r.json()["detail"].lower()


async def test_org_structure_and_employee_flow(env):
    c, _ = env
    h, _d = await register(c, "S Co", "s@s.io")
    br = (await c.post("/api/v1/branches", headers=h, json={"name": "HQ", "city": "Chennai"})).json()
    dp = (await c.post("/api/v1/departments", headers=h, json={"name": "Eng", "branch_id": br["id"]})).json()
    tm = (await c.post("/api/v1/teams", headers=h, json={"name": "Backend", "department_id": dp["id"]})).json()
    e = (await c.post("/api/v1/employees", headers=h, json={"employee_code": "A1", "full_name": "Asha", "email": "asha@s.io",
                                                           "branch_id": br["id"], "department_id": dp["id"], "team_id": tm["id"]})).json()
    assert (await c.post("/api/v1/employees", headers=h, json={"employee_code": "A1", "full_name": "Dup"})).status_code == 409
    assert (await c.get("/api/v1/employees", headers=h, params={"department_id": dp["id"]})).json()["total"] == 1
    assert (await c.get("/api/v1/employees", headers=h, params={"q": "ash"})).json()["total"] == 1
    assert (await c.patch(f"/api/v1/employees/{e['id']}", headers=h, json={"job_title": "Dev"})).json()["job_title"] == "Dev"
    assert (await c.delete(f"/api/v1/employees/{e['id']}", headers=h)).status_code == 204
    assert (await c.get(f"/api/v1/employees/{e['id']}", headers=h)).json()["is_active"] is False
    assert (await c.patch(f"/api/v1/branches/{br['id']}", headers=h, json={"is_active": False})).json()["is_active"] is False
    assert (await c.patch("/api/v1/organizations/current", headers=h, json={"name": "S Company"})).json()["name"] == "S Company"


async def test_audit_log_scoped_and_records_actions(env):
    c, maker = env
    ha, _ = await register(c, "Au A", "a@au.io")
    hb, _ = await register(c, "Au B", "b@au.io")
    await c.post("/api/v1/employees", headers=ha, json={"employee_code": "1", "full_name": "x"})
    await c.post("/api/v1/auth/login", json={"email": "a@au.io", "password": "wrongwrong"})
    logs = (await c.get("/api/v1/audit-logs", headers=ha)).json()
    actions = {x["action"] for x in logs["items"]}
    assert {"auth.register", "employee.create", "auth.login_failed"} <= actions
    assert all("password" not in (x["detail"] or "").lower() for x in logs["items"])
    assert {x["action"] for x in (await c.get("/api/v1/audit-logs", headers=hb)).json()["items"]} == {"auth.register"}
    assert (await c.get("/api/v1/audit-logs", headers=ha, params={"action": "employee.create"})).json()["total"] == 1


async def test_suspended_org_blocked_and_super_admin_platform(env):
    c, maker = env
    h, d = await register(c, "Sus Co", "s@sus.io")
    async with maker() as s:
        s.add(User(email="root@platform.io", hashed_password=hash_password(PW), full_name="Root", role=Role.SUPER_ADMIN))
        await s.commit()
    root = {"Authorization": "Bearer " + (await c.post("/api/v1/auth/login", json={"email": "root@platform.io", "password": PW})).json()["access_token"]}
    assert (await c.get("/api/v1/platform/organizations", headers=h)).status_code == 403  # tenant admin is not platform admin
    assert (await c.get("/api/v1/platform/organizations", headers=root)).json()["total"] == 1
    assert (await c.get("/api/v1/employees", headers=root)).status_code == 403  # must name an org
    assert (await c.get("/api/v1/employees", headers=root, params={"org_id": d["organization_id"]})).status_code == 200
    r = await c.patch(f"/api/v1/platform/organizations/{d['organization_id']}", headers=root, json={"is_active": False})
    assert r.json()["is_active"] is False
    assert (await c.get("/api/v1/auth/me", headers=h)).status_code == 403  # existing token blocked
    assert (await c.post("/api/v1/auth/login", json={"email": "s@sus.io", "password": PW})).status_code == 403


async def test_passwords_stored_hashed(env):
    c, maker = env
    await register(c, "H Co", "h@h.io")
    async with maker() as s:
        u = (await s.execute(select(User).where(User.email == "h@h.io"))).scalar_one()
        assert u.hashed_password.startswith("$argon2") and PW not in u.hashed_password
        assert (await s.execute(select(AuditLog))).scalars().first() is not None
