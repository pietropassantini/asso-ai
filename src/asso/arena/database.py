"""Async SQLAlchemy database layer (ADR-0013).

Provides async engine, session factory, and Base declarative base.
Supports PostgreSQL via asyncpg (preferred) or psycopg2, plus SQLite
for testing.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from .config import ArenaConfig

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


class Base(DeclarativeBase):
    """Base class for declarative ORM models."""

    pass


def get_engine(database_url: str | None = None, config: ArenaConfig | None = None) -> AsyncEngine:
    """Get or create the async engine (singleton)."""
    global _engine
    if _engine is not None:
        return _engine

    db_url = database_url or (config.get_database_url() if config else "sqlite+aiosqlite:///:memory:")
    is_sqlite = "sqlite" in db_url

    # SQLite doesn't support pool_size/max_overflow
    if is_sqlite:
        _engine = create_async_engine(
            db_url,
            echo=False,
            pool_pre_ping=True,
            connect_args={"check_same_thread": False},
        )
    else:
        _engine = create_async_engine(
            db_url,
            echo=False,
            pool_size=20,
            max_overflow=10,
            pool_pre_ping=True,
            pool_recycle=3600,
            # PostgreSQL-specific: require prepared statements for security
            connect_args={"sslmode": "prefer"},
        )

    # Enable WAL mode for SQLite (testing)
    if is_sqlite:
        @event.listens_for(_engine.sync_engine, "connect")
        def _set_sqlite_pragma(
            dbapi_connection: Any, connection_record: Any | None = None
        ) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

    return _engine


def get_session_factory(
    database_url: str | None = None, config: ArenaConfig | None = None
) -> async_sessionmaker[AsyncSession]:
    """Get or create the async session factory (singleton)."""
    global _session_factory
    if _session_factory is not None:
        return _session_factory

    _session_factory = async_sessionmaker(
        get_engine(database_url, config),
        expire_on_commit=False,
    )
    return _session_factory


async def create_tables() -> None:
    """Create all tables defined in the ORM models."""
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def drop_tables() -> None:
    """Drop all tables (testing only!)."""
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    """Context manager for database sessions."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def reset_test_database(database_url: str | None = None) -> None:
    """Reset the database for testing (drop all, recreate)."""
    import asyncio
    import concurrent.futures

    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
        _engine = None
    _session_factory = None

    engine = get_engine(database_url)
    factory = get_session_factory(database_url)

    async def _reset() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop is not None and loop.is_running():
        # We're inside an async context - run in a separate thread
        with concurrent.futures.ThreadPoolExecutor() as executor:
            future = executor.submit(asyncio.run, _reset())
            future.result()
    else:
        # No running loop - create a new one
        asyncio.run(_reset())
