"""Editions: creation with the genesis ledger anchor and the official lock.

ADR-0013 requires an edition to be born with a ledger anchor at genesis, and
every official operation on an edition (anchor read → ledger mutations →
PostgreSQL commit) to be serialized. This module provides both:

- :func:`create_edition` writes the ``Edition`` row **and** its
  ``LedgerAnchor(GENESIS, 0)`` in one transaction, so a populated ledger can
  never coexist with a missing anchor by construction;
- :func:`edition_operation_lock` is an exclusive, cross-process lock per
  edition: a PostgreSQL session-level advisory lock on a dedicated
  connection (released after the finalize transaction commits) and an
  in-process lock for SQLite, which has no advisory locks. A second official
  operation on the same edition fails fast with ``EditionBusy``.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from asso.bench.ledger import GENESIS

from .database import get_engine
from .errors import EditionBusy
from .models import Edition, EditionStatus, LedgerAnchor

_LOCAL_LOCKS: dict[str, asyncio.Lock] = {}
_LOCK_NAMESPACE = "asso.arena.edition:"


def _local_lock(database_url: str, edition_id: str) -> asyncio.Lock:
    key = f"{database_url}|{edition_id}"
    lock = _LOCAL_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _LOCAL_LOCKS[key] = lock
    return lock


async def create_edition(
    session: AsyncSession, name: str, *, status: EditionStatus = EditionStatus.ACTIVE
) -> Edition:
    """Create an edition and its genesis ledger anchor in one transaction."""
    edition = Edition(id=str(uuid.uuid4()), name=name, status=status)
    session.add(edition)
    await session.flush()
    session.add(LedgerAnchor(edition_id=edition.id, head=GENESIS, seq=0))
    await session.flush()
    return edition


async def anchor_of(session: AsyncSession, edition_id: str) -> tuple[str, int]:
    """The DB anchor of an edition (genesis when the row is somehow absent)."""
    row = await session.get(LedgerAnchor, edition_id)
    if row is None:
        return (GENESIS, 0)
    return (row.head, row.seq)


@asynccontextmanager
async def edition_operation_lock(database_url: str, edition_id: str) -> AsyncIterator[None]:
    """Serialize official operations on one edition across processes.

    PostgreSQL: ``pg_try_advisory_lock`` on a dedicated connection, released
    when the block exits (after the caller's finalize transaction committed).
    SQLite: an in-process lock, since SQLite has no advisory locks and the
    arena uses it for single-process development and tests.
    """
    key = _LOCK_NAMESPACE + edition_id
    local = _local_lock(database_url, edition_id)
    if local.locked():
        raise EditionBusy(edition_id)
    await local.acquire()
    connection = None
    try:
        engine = get_engine(database_url)
        if engine.dialect.name == "postgresql":
            connection = await engine.connect()
            acquired = (
                await connection.execute(
                    select(text("pg_try_advisory_lock(hashtext(:key))")),
                    {"key": key},
                )
            ).scalar()
            if not acquired:
                raise EditionBusy(edition_id)
        yield
    finally:
        if connection is not None:
            try:
                await connection.execute(
                    select(text("pg_advisory_unlock(hashtext(:key))")), {"key": key}
                )
                await connection.commit()
            finally:
                await connection.close()
        local.release()


__all__ = [
    "anchor_of",
    "create_edition",
    "edition_operation_lock",
]
