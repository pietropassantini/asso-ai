"""ASSO Arena backend (ADR-0013): registry, tournaments, queue, runner, API.

Public entry points:

- ``python -m asso.arena`` / ``python -m asso.arena.server`` — the FastAPI service
- ``python -m asso.arena.runner`` — the dedicated job runner
- ``python -m asso.arena.admin`` — the operator provisioning tool
- ``python -m asso.arena.migrate`` — runnable Alembic migrations
"""

from __future__ import annotations

__version__ = "0.1.0"
