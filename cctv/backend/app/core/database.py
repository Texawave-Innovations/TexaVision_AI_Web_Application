"""Async SQLAlchemy engine + session factory.
All database interaction goes through get_db() dependency.
Never imports credentials — they come from SaaSSettings via environment.
"""
from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .settings import get_saas_settings

log = logging.getLogger("database")

_settings = get_saas_settings()

engine = create_async_engine(
    _settings.database_url,
    echo=_settings.debug,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    """Single declarative base shared by all SaaS models."""
    pass


async def get_db() -> AsyncSession:
    """FastAPI dependency — yields an async session, commits on success, rolls back on error."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def check_db_connection() -> dict:
    """Health probe — returns status dict, never raises."""
    from sqlalchemy import text
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(text("SELECT 1"))
            result.fetchone()
        return {"status": "ok", "database": "connected"}
    except Exception as e:
        log.error("Database health check failed: %s", e)
        return {"status": "error", "database": str(e)}
