"""Regression test: POST /auth/register must commit BEFORE it returns tokens.

Bug (found in Phase 5 browser testing): register() returned its tokens before the database commit finished, because the
get_db dependency commits in its teardown, which can run after the response has been sent. A client that used the token
immediately intermittently got 401 "User not found or inactive".

The fixture below models that worst case deterministically: its get_db NEVER commits in teardown (it rolls back instead),
so anything the endpoint has not committed by itself is gone by the time the client makes its next request. The test then
uses the new token immediately. Backed by in-memory SQLite, like the other Phase 3 API tests.
"""
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.database import Base, get_db
from app.core.ratelimit import login_limiter
from app.main import app
from app.models import Organization, RefreshToken, User

PW = "Correct-Horse-9"


@pytest_asyncio.fixture
async def env():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _get_db_without_teardown_commit():
        async with maker() as s:
            yield s
            await s.rollback()          # the late teardown commit has NOT happened: only explicit commits survive

    app.dependency_overrides[get_db] = _get_db_without_teardown_commit
    login_limiter._fails.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c, maker
    app.dependency_overrides.clear()
    await engine.dispose()


async def _register(c, tag):
    r = await c.post("/api/v1/auth/register", json={"company_name": f"Race Co {tag}", "full_name": "Admin",
                                                    "email": f"race-{tag}@example.com", "password": PW})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.asyncio
async def test_new_user_is_retrievable_immediately_after_registration(env):
    c, maker = env
    d = await _register(c, "a")
    # The very next request, with the freshly issued token, must find the user (this was the intermittent 401).
    me = await c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {d['access_token']}"})
    assert me.status_code == 200, me.text
    assert me.json()["user"]["email"] == "race-a@example.com"
    assert me.json()["user"]["organization_id"] == d["organization_id"]
    # ...and the rows are durable in a brand-new session, not just visible inside the request's own session.
    async with maker() as s:
        assert (await s.execute(select(User).where(User.email == "race-a@example.com"))).scalar_one_or_none() is not None
        assert (await s.execute(select(Organization).where(Organization.slug == "race-co-a"))).scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_refresh_token_from_registration_works_immediately(env):
    c, maker = env
    d = await _register(c, "b")
    async with maker() as s:           # the refresh-token row issued during registration was committed too
        assert (await s.execute(select(RefreshToken))).scalars().first() is not None
    r = await c.post("/api/v1/auth/refresh", json={"refresh_token": d["refresh_token"]})
    assert r.status_code == 200, r.text
