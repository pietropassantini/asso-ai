"""Fixtures for the arena test suite.

Unit tests run on a per-test SQLite database (file-backed under tmp_path);
PostgreSQL integration tests activate via ``ARENA_TEST_POSTGRES_URL`` and
the ``arena_postgres`` marker. Real strict-isolation execution is
Linux-only (ADR-0013: fail closed elsewhere).
"""

from __future__ import annotations

import os
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from asso.arena.app import create_app
from asso.arena.auth import Actor, AuthService
from asso.arena.config import ArenaConfig
from asso.arena.database import (
    create_all,
    dispose,
    get_session_factory,
    session_scope,
)
from asso.arena.editions import create_edition
from asso.arena.freeze import record_freeze
from asso.arena.models import Role

LINUX = sys.platform.startswith("linux")

POSTGRES_URL = os.environ.get("ARENA_TEST_POSTGRES_URL")

# Test fixture: the ADR-0012 signed-off tag recorded before any pilot runs.
FROZEN_TAG = "asso-bench-protocol-0.1.0"
FROZEN_COMMIT = "a" * 40


async def record_test_freeze(database_url: str) -> None:
    """Record the freeze provenance an official tournament must quote."""
    async with session_scope(database_url) as session:
        await record_freeze(
            session,
            tag=FROZEN_TAG,
            commit_sha=FROZEN_COMMIT,
            approved_by="test-human-sign-off",
            trusted_commit=FROZEN_COMMIT,
        )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if POSTGRES_URL:
        return
    skip = pytest.mark.skip(reason="ARENA_TEST_POSTGRES_URL not set")
    for item in items:
        if "arena_postgres" in item.keywords:
            item.add_marker(skip)


def make_config(database_url: str, storage_dir: Path, **overrides: object) -> ArenaConfig:
    kwargs: dict[str, object] = {
        "database_url": database_url,
        "storage_dir": storage_dir,
        "rate_limit_per_minute": 1000,
        "rate_limit_burst": 1000,
        "job_lease_seconds": 60,
        "heartbeat_interval_seconds": 5.0,
        "runner_poll_interval_seconds": 0.01,
    }
    kwargs.update(overrides)
    return ArenaConfig(**kwargs)  # type: ignore[arg-type]


@pytest_asyncio.fixture
async def database_url(tmp_path: Path) -> AsyncIterator[str]:
    """A fresh file-backed SQLite database per test."""
    url = f"sqlite+aiosqlite:///{tmp_path.as_posix()}/arena.db"
    await create_all(url)
    yield url
    await dispose(url)


@pytest.fixture
def storage_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "storage"
    directory.mkdir()
    return directory


@pytest_asyncio.fixture
async def config(database_url: str, storage_dir: Path) -> AsyncIterator[ArenaConfig]:
    yield make_config(database_url, storage_dir)


@pytest_asyncio.fixture
async def edition_id(database_url: str) -> AsyncIterator[str]:
    new_id = ""
    async with session_scope(database_url) as session:
        edition = await create_edition(session, f"test-edition-{uuid.uuid4().hex[:8]}")
        new_id = edition.id
    # The fixture edition has its protocol freeze recorded; official-admission
    # tests that need it absent create a separate edition explicitly.
    await record_test_freeze(database_url)
    yield new_id


@pytest_asyncio.fixture
async def principals(database_url: str, edition_id: str) -> AsyncIterator[dict[str, str]]:
    """Provision admin, coach and student credentials; tokens returned once."""
    tokens: dict[str, str] = {}
    async with session_scope(database_url) as session:
        service = AuthService(session)
        for name, role in (
            ("admin", Role.ADMIN),
            ("coach", Role.COACH),
            ("student", Role.STUDENT),
        ):
            principal, token = await service.provision(
                label=name, role=role, edition_id=edition_id if role != Role.ADMIN else None
            )
            tokens[name] = token
            tokens[f"{name}_id"] = principal.id
    yield tokens


@pytest_asyncio.fixture
async def other_edition_id(database_url: str) -> AsyncIterator[str]:
    new_id = ""
    async with session_scope(database_url) as session:
        edition = await create_edition(session, f"other-edition-{uuid.uuid4().hex[:8]}")
        new_id = edition.id
    yield new_id


@pytest_asyncio.fixture
async def other_principals(
    database_url: str, other_edition_id: str
) -> AsyncIterator[dict[str, str]]:
    tokens: dict[str, str] = {}
    async with session_scope(database_url) as session:
        service = AuthService(session)
        principal, token = await service.provision(
            label="coach-b", role=Role.COACH, edition_id=other_edition_id
        )
        tokens["coach"] = token
        tokens["coach_id"] = principal.id
    yield tokens


@pytest_asyncio.fixture
async def app(config: ArenaConfig) -> AsyncIterator[FastAPI]:
    application = create_app(config)
    yield application
    engine = get_session_factory(config.database_url)
    del engine


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://arena") as ac:
        yield ac


@pytest_asyncio.fixture
async def session(database_url: str) -> AsyncIterator[AsyncSession]:
    """A plain (non-committing) session for direct service-layer tests."""
    factory = get_session_factory(database_url)
    async with factory() as s:
        yield s
        await s.rollback()


def admin_actor() -> Actor:
    return Actor(id="test-admin", label="admin", role=Role.ADMIN, edition_id=None)


def coach_actor(edition_id: str) -> Actor:
    return Actor(id="test-coach", label="coach", role=Role.COACH, edition_id=edition_id)
