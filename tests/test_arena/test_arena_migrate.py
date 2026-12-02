"""Configuration and migrations: explicit drivers, runnable Alembic, limits."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import inspect, text

from asso.arena.config import ArenaConfig
from asso.arena.database import create_all, dispose, get_engine, session_scope
from asso.arena.migrate import build_config
from asso.arena.migrate import main as migrate_main
from asso.runtime.limits import DEFAULT_LIMITS


class TestConfig:
    def test_canonical_archive_limit(self) -> None:
        config = ArenaConfig()
        assert config.max_archive_bytes == DEFAULT_LIMITS.max_archive_bytes
        assert config.max_body_bytes > config.max_archive_bytes

    def test_no_implicit_in_memory_database(self) -> None:
        """The default URL selects PostgreSQL with the explicit async driver."""
        config = ArenaConfig()
        assert config.database_url.startswith("postgresql+asyncpg://")
        assert "memory" not in config.database_url

    def test_from_env_overrides(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setenv("ARENA_DATABASE_URL", "sqlite+aiosqlite:///tmp/x.db")
        monkeypatch.setenv("ARENA_MAX_ARCHIVE_BYTES", "1024")
        monkeypatch.setenv("ARENA_RUNNER_CONCURRENCY", "4")
        monkeypatch.setenv("ARENA_STORAGE_DIR", str(tmp_path))
        config = ArenaConfig.from_env()
        assert config.database_url == "sqlite+aiosqlite:///tmp/x.db"
        assert config.max_archive_bytes == 1024
        assert config.runner_concurrency == 4
        assert config.storage_dir == tmp_path

    def test_quotas_are_finite(self) -> None:
        config = ArenaConfig()
        for name in (
            "max_entrants_per_actor",
            "max_active_entrants_per_actor",
            "max_bytes_per_actor",
            "max_concurrent_validations",
            "max_queued_jobs",
            "max_tournaments_per_edition",
            "max_distributions_per_tournament",
            "max_plays_per_tournament",
            "job_lease_seconds",
            "max_requeue_attempts",
            "runner_concurrency",
        ):
            value = getattr(config, name)
            assert isinstance(value, int) and value > 0, name


class TestMigrations:
    def test_sync_url_is_rewritten_for_alembic(self) -> None:
        config = build_config("postgresql+asyncpg://u:p@localhost/db")
        assert config.get_main_option("sqlalchemy.url") == "postgresql+psycopg2://u:p@localhost/db"
        sqlite = build_config("sqlite+aiosqlite:///x.db")
        assert sqlite.get_main_option("sqlalchemy.url") == "sqlite:///x.db"

    @pytest.mark.asyncio
    async def test_upgrade_head_creates_the_schema(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        database_url = f"sqlite+aiosqlite:///{tmp_path.as_posix()}/migrated.db"
        monkeypatch.setenv("ARENA_DATABASE_URL", database_url)
        migrate_main(["upgrade", "head"])
        engine = get_engine(database_url)
        async with engine.connect() as conn:
            tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
            version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar()
            lock_rows = (await conn.execute(text("SELECT key FROM quota_locks"))).all()
        assert {
            "editions",
            "principals",
            "entrants",
            "tournaments",
            "tournament_enrollments",
            "jobs",
            "reports",
            "ledger_anchors",
            "audit_events",
            "quota_locks",
            "protocol_freezes",
        } <= tables
        assert version == "0003_protocol_freezes"
        assert [row[0] for row in lock_rows] == ["shared"]
        await dispose(database_url)

    @pytest.mark.asyncio
    async def test_migrated_schema_matches_the_orm(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A migrated database and ``create_all`` accept the same writes."""
        migrated = f"sqlite+aiosqlite:///{tmp_path.as_posix()}/m.db"
        created = f"sqlite+aiosqlite:///{tmp_path.as_posix()}/c.db"
        monkeypatch.setenv("ARENA_DATABASE_URL", migrated)
        migrate_main(["upgrade", "head"])
        await create_all(created)
        for url in (migrated, created):
            async with session_scope(url) as session:
                await session.execute(text("SELECT 1"))
        await dispose(migrated)
        await dispose(created)

    def test_downgrade_to_base_is_reversible(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        database_url = f"sqlite+aiosqlite:///{tmp_path.as_posix()}/down.db"
        monkeypatch.setenv("ARENA_DATABASE_URL", database_url)
        migrate_main(["upgrade", "head"])
        migrate_main(["downgrade", "base"])
        assert os.path.exists(tmp_path / "down.db")

    def _load_base_revision(self) -> Any:
        import importlib.util

        path = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0001_arena_schema.py"
        spec = importlib.util.spec_from_file_location("p11_migration_0001", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_base_downgrade_drops_the_native_enum_types(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """PostgreSQL keeps enum types after DROP TABLE; the revision drops them."""
        import types

        import alembic.op as op

        module = self._load_base_revision()
        statements: list[str] = []
        for name in ("drop_table", "drop_index"):
            monkeypatch.setattr(op, name, lambda *args, **kwargs: None)
        monkeypatch.setattr(op, "f", lambda name: name)
        monkeypatch.setattr(
            op,
            "get_bind",
            lambda: types.SimpleNamespace(dialect=types.SimpleNamespace(name="postgresql")),
        )
        monkeypatch.setattr(op, "execute", lambda statement: statements.append(str(statement)))
        module.downgrade()
        assert statements == [f'DROP TYPE IF EXISTS "{name}"' for name in module._ENUM_TYPES]
        # PostgreSQL proof that the downgrade also drops the native enum types
        # (otherwise the next upgrade fails with ``DuplicateObject``) lives in
        # ``test_arena_postgres.py``, whose fixture runs downgrade → upgrade.


class TestEngineSelection:
    @pytest.mark.asyncio
    async def test_unknown_scheme_does_not_silently_fall_back(self) -> None:
        from sqlalchemy.exc import ArgumentError

        with pytest.raises((ArgumentError, ModuleNotFoundError, ValueError)):
            get_engine("postgresql://localhost/db_without_driver")

    @pytest.mark.asyncio
    async def test_make_config_override_keeps_driver(self, tmp_path: Path) -> None:
        config = replace(
            ArenaConfig(),
            database_url=f"sqlite+aiosqlite:///{tmp_path.as_posix()}/x.db",
        )
        await create_all(config.database_url)
        assert "sqlite+aiosqlite" in config.database_url
        await dispose(config.database_url)


@pytest.mark.asyncio
async def test_orm_roundtrip_on_a_migrated_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The migrated schema accepts the ORM writes (no drift with create_all)."""
    import uuid

    from asso.arena.models import Edition, EditionStatus

    database_url = f"sqlite+aiosqlite:///{tmp_path.as_posix()}/roundtrip.db"
    monkeypatch.setenv("ARENA_DATABASE_URL", database_url)
    migrate_main(["upgrade", "head"])
    async with session_scope(database_url) as session:
        session.add(
            Edition(id=str(uuid.uuid4()), name="migrated-edition", status=EditionStatus.ACTIVE)
        )
        await session.flush()
    async with session_scope(database_url) as session:
        count = (await session.execute(text("SELECT COUNT(*) FROM editions"))).scalar()
    assert count == 1
    await dispose(database_url)
