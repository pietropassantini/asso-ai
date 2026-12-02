"""Async SQLAlchemy layer (ADR-0013).

Engines are cached per database URL and use an explicit async driver
(``postgresql+asyncpg`` or ``sqlite+aiosqlite``). The lease logic uses the
database clock (:func:`db_clock`) so that lease expiry is consistent across
processes. SQLite is supported for the unit-test suite only; PostgreSQL is
the production contract.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    """Base class for the arena ORM models."""


_engines: dict[str, AsyncEngine] = {}
_factories: dict[str, async_sessionmaker[AsyncSession]] = {}


def as_utc(value: datetime | None) -> datetime | None:
    """Normalize a datetime read back from the database to aware UTC.

    SQLite stores datetimes without offset; the arena always writes UTC.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def utcnow() -> datetime:
    """Current UTC time (Python clock; use :func:`db_clock` for leases)."""
    return datetime.now(UTC)


def get_engine(database_url: str) -> AsyncEngine:
    """Return the cached async engine for ``database_url``."""
    engine = _engines.get(database_url)
    if engine is not None:
        return engine
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite:
        in_memory = ":memory:" in database_url or "mode=memory" in database_url
        engine = create_async_engine(
            database_url,
            echo=False,
            poolclass=StaticPool if in_memory else None,
            connect_args={"check_same_thread": False},
        )
    else:
        engine = create_async_engine(
            database_url,
            echo=False,
            pool_size=10,
            max_overflow=10,
            pool_pre_ping=True,
            pool_recycle=3600,
        )
    if is_sqlite:

        @event.listens_for(engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection: Any, connection_record: Any | None = None) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    _engines[database_url] = engine
    return engine


def get_session_factory(database_url: str) -> async_sessionmaker[AsyncSession]:
    """Return the cached session factory bound to ``database_url``."""
    factory = _factories.get(database_url)
    if factory is None:
        factory = async_sessionmaker(
            get_engine(database_url),
            expire_on_commit=False,
        )
        _factories[database_url] = factory
    return factory


async def db_clock(session: AsyncSession) -> datetime:
    """The current time according to the database (lease authority)."""
    result = await session.execute(select(func.now()))
    value = result.scalar_one()
    if not isinstance(value, datetime):  # pragma: no cover - dialect contract
        raise RuntimeError("the database clock is not a datetime")
    return as_utc(value) or utcnow()


async def create_all(database_url: str) -> None:
    """Create all arena tables (development/test bootstrap; migrations in prod)."""
    engine = get_engine(database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def drop_all(database_url: str) -> None:
    """Drop all arena tables (test helper only)."""
    engine = get_engine(database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


async def dispose(database_url: str) -> None:
    """Dispose the cached engine for ``database_url`` (tests)."""
    engine = _engines.pop(database_url, None)
    factory = _factories.pop(database_url, None)
    del factory
    if engine is not None:
        await engine.dispose()


async def dispose_all() -> None:
    """Dispose every cached engine (test shutdown)."""
    for url in list(_engines):
        await dispose(url)


def session_factory_maker(database_url: str) -> async_sessionmaker[AsyncSession]:
    """A fresh (uncached) session factory, e.g. for the dedicated runner."""
    return async_sessionmaker(
        get_engine(database_url),
        expire_on_commit=False,
    )


# The public transaction-scoped session context manager used across services.


@asynccontextmanager
async def session_scope(database_url: str) -> AsyncIterator[AsyncSession]:
    """Yield a transactional session against ``database_url``.

    Commits on success, rolls back on any exception, so service-layer
    flushes become durable exactly once per scope.
    """
    factory = get_session_factory(database_url)
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


__all__ = [
    "Base",
    "as_utc",
    "create_all",
    "db_clock",
    "dispose",
    "dispose_all",
    "get_engine",
    "get_session_factory",
    "session_factory_maker",
    "session_scope",
    "utcnow",
]
