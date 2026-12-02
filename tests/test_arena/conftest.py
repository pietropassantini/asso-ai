"""Test fixtures for Arena tests.

Provides async database session, config, and test clients.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.asso.arena.config import ArenaConfig
from src.asso.arena.database import Base, reset_test_database
from src.asso.arena.models import Entrant, Job, Tournament, TournamentEntrant


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
def event_loop():
    """Create a session-scoped event loop."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def test_database_url():
    """Return the test database URL (in-memory SQLite)."""
    return "sqlite+aiosqlite:///:memory:"


@pytest.fixture(scope="session")
def test_config(test_database_url: str) -> ArenaConfig:
    """Return a test configuration with in-memory database."""
    return ArenaConfig(
        database_url=test_database_url,
        auth_enabled=False,
        max_archive_bytes=21 * 1024 * 1024,
        max_entrants_per_user=100,
        max_active_entrants_per_user=10,
        max_tournaments_per_user=20,
        max_jobs_per_user=50,
        job_lease_seconds=300,
    )


@pytest_asyncio.fixture(autouse=True)
async def setup_test_database(test_database_url: str):
    """Set up and tear down the test database before each test."""
    from src.asso.arena.database import get_engine, get_session_factory

    # Reset the database
    reset_test_database(test_database_url)

    # Create tables
    engine = get_engine(test_database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield

    # Cleanup
    reset_test_database(test_database_url)


@pytest_asyncio.fixture()
async def session(test_database_url: str) -> AsyncIterator[AsyncSession]:
    """Provide a transactional database session."""
    from src.asso.arena.database import get_engine, get_session_factory

    engine = get_engine(test_database_url)
    factory = get_session_factory(test_database_url)

    async with factory() as s:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield s
        await s.rollback()

    # Don't dispose - engine is managed by get_engine singleton


@pytest.fixture()
def test_user_id() -> str:
    """Return a test user ID."""
    return "test-user-001"


@pytest.fixture()
def test_entrant_data() -> dict:
    """Return test entrant data."""
    return {
        "user_id": "test-user-001",
        "filename": "test-model.asso",
    }


@pytest.fixture()
def test_tournament_data() -> dict:
    """Return test tournament data."""
    return {
        "name": "Test Tournament",
        "description": "A test tournament",
        "user_id": "test-user-001",
        "max_rounds": 5,
        "min_rounds": 2,
        "max_candidates_per_round": 50,
    }
