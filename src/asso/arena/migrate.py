"""Runnable database migrations for the arena (Alembic wrapper).

``python -m asso.arena.migrate upgrade`` applies every pending migration to
the database named by ``ARENA_DATABASE_URL`` (default
``postgresql+asyncpg://localhost:5432/asso_arena``). Alembic runs on the
equivalent **sync** driver: the asyncpg URL is rewritten to ``psycopg2``
for the migration engine only. The migration scripts live in ``alembic/``.
"""

from __future__ import annotations

import os
from pathlib import Path

from alembic.config import Config

from alembic import command

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ALEMBIC_INI = _REPO_ROOT / "alembic.ini"


def _sync_url(database_url: str) -> str:
    if database_url.startswith("postgresql+asyncpg://"):
        return database_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://", 1)
    if database_url.startswith("sqlite+aiosqlite://"):
        return database_url.replace("sqlite+aiosqlite://", "sqlite://", 1)
    return database_url


def build_config(database_url: str | None = None) -> Config:
    url = database_url or os.environ.get(
        "ARENA_DATABASE_URL", "postgresql+asyncpg://localhost:5432/asso_arena"
    )
    config = Config(str(_ALEMBIC_INI))
    config.set_main_option("script_location", str(_REPO_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", _sync_url(url))
    return config


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else ["upgrade", "head"])
    config = build_config()
    if args[:1] == ["upgrade"]:
        command.upgrade(config, args[1] if len(args) > 1 else "head")
    elif args[:1] == ["downgrade"]:
        command.downgrade(config, args[1] if len(args) > 1 else "-1")
    elif args[:1] == ["heads"]:
        command.heads(config)
    elif args[:1] == ["current"]:
        command.current(config)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
