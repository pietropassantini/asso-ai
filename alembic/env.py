"""Alembic configuration for Arena database migrations."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context

# Add the project src to the path
_project_root = Path(__file__).resolve().parent.parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from asso.arena.database import Base  # noqa: E402
from asso.arena.models import *  # noqa: E402,F403,F401

# Alembic Config object
config = context.config

# Override sqlalchemy.url from environment
import os  # noqa: E402
db_url = os.environ.get(
    "ARENA_DATABASE_URL",
    "postgresql://localhost:5432/asso_arena",
)
config.set_main_option("sqlalchemy.url", db_url)

# Logging setup
fileConfig(config.config_file_name)
logger = logging.getLogger("alembic.env")


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    engine = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    connection = engine.connect()
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
    )

    try:
        with context.begin_transaction():
            context.run_migrations()
    finally:
        connection.close()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
