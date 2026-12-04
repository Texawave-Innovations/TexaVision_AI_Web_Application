import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.database import Base


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_real_smtp(monkeypatch):
    """Tests must never read the real .env SMTP login or send mail. Tests that need SMTP set their own config."""
    import app.notifications.mailer as mailer
    monkeypatch.setattr(mailer, "load_config", lambda: None)


@pytest.fixture(autouse=True)
def _fresh_limiters():
    """Throttles are per process; every test starts clean and registration is effectively unlimited unless a test lowers it."""
    from app.core import ratelimit as rl
    for lim in (rl.login_limiter, rl.register_limiter, rl.forgot_limiter, rl.reset_limiter):
        lim._fails.clear()
    rl.register_limiter.max = 10_000
    yield
    rl.register_limiter.max = 5
