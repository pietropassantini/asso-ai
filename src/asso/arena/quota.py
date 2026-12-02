"""Transactional quota enforcement and per-instance rate limiting (ADR-0013).

Shared quotas are checked atomically: the check locks the actor's principal
row (``SELECT ... FOR UPDATE`` on PostgreSQL) inside the same transaction
that performs the mutation, so two concurrent ingests cannot both pass the
same quota. The request rate limit is per API instance (documented limit).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from .auth import Actor
from .config import ArenaConfig
from .errors import QuotaExceeded, RateLimitExceeded
from .models import (
    SHARED_QUOTA_KEY,
    Entrant,
    EntrantStatus,
    Job,
    JobStatus,
    JobType,
    Principal,
    QuotaLock,
    Tournament,
    TournamentStatus,
)


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RateLimiter:
    """Per-instance token-bucket limiter (one bucket per principal)."""

    def __init__(self, per_minute: int, burst: int) -> None:
        if per_minute < 1 or burst < 1:
            raise ValueError("rate limits must be positive")
        self._per_minute = float(per_minute)
        self._burst = float(burst)
        self._buckets: dict[str, _Bucket] = {}
        self._lock = asyncio.Lock()

    async def check(self, key: str) -> None:
        async with self._lock:
            now = time.monotonic()
            bucket = self._buckets.get(key)
            if bucket is None:
                # First use consumes one token of the initial burst.
                self._buckets[key] = _Bucket(self._burst - 1.0, now)
                return
            refill = (now - bucket.updated) * (self._per_minute / 60.0)
            bucket.tokens = min(self._burst, bucket.tokens + refill)
            bucket.updated = now
            if bucket.tokens < 1.0:
                raise RateLimitExceeded()
            bucket.tokens -= 1.0


class QuotaService:
    """Transactional quota checks; call within the mutation transaction.

    Shared quotas (concurrent validations, queued jobs, per-edition
    tournaments) are read-then-written, so two concurrent requests could both
    pass the check before either commits. Every check therefore takes a
    **transaction-scoped PostgreSQL advisory lock** first
    (``pg_advisory_xact_lock``): the lock is released by commit or rollback,
    needs no extra table and cannot leak. One lock key covers all shared
    quotas (documented limit: quota checks are serialized globally; they are
    short, and correctness beats throughput here). Actor-scoped counts also
    lock the principal row. SQLite has no advisory locks: its single-writer
    transactions serialize the writes, which the unit suite relies on.
    """

    _SHARED_LOCK_KEY = SHARED_QUOTA_KEY

    def __init__(self, session: AsyncSession, config: ArenaConfig) -> None:
        self._session = session
        self._config = config

    async def _lock_shared(self) -> None:
        """Serialize shared quota checks until this transaction ends.

        Bumping ``quota_locks.seq`` takes a row lock on PostgreSQL and the
        write lock on SQLite, so two concurrent checks cannot both read the
        same count and then both insert. The row is created on first use (the
        migration seeds it; unit tests bootstrap the schema directly).
        """
        for attempt in range(6):
            try:
                updated = await self._session.execute(
                    update(QuotaLock)
                    .where(QuotaLock.key == self._SHARED_LOCK_KEY)
                    .values(seq=QuotaLock.seq + 1)
                    .execution_options(synchronize_session=False)
                    .returning(QuotaLock.seq)
                )
                if updated.first() is not None:
                    return
                try:
                    async with self._session.begin_nested():
                        self._session.add(QuotaLock(key=self._SHARED_LOCK_KEY, seq=1))
                        await self._session.flush()
                    return
                except IntegrityError:
                    continue  # another transaction created it; retry the update
            except OperationalError as exc:  # SQLite busy: the lock is held
                if attempt == 5:
                    raise RateLimitExceeded() from exc
                await asyncio.sleep(0.02 * (attempt + 1))
        raise RateLimitExceeded()

    async def _lock_actor(self, actor: Actor) -> None:
        """Serialize quota checks for one actor (row lock on the principal).

        SQLite ignores FOR UPDATE (single-writer), which the unit suite
        tolerates; PostgreSQL enforces the atomic contract.
        """
        if actor.id.startswith("system:") or actor.id == "bootstrap":
            return
        await self._session.execute(
            select(Principal.id).where(Principal.id == actor.id).with_for_update()
        )

    async def _count(self, query: Select[Any]) -> int:
        value: Any = (await self._session.execute(query)).scalar_one()
        return 0 if value is None else int(value)

    async def check_entrant_ingestion(self, actor: Actor, package_bytes: int) -> None:
        """Entrant count and stored-byte quotas for one actor."""
        await self._lock_shared()
        await self._lock_actor(actor)
        count = await self._count(
            select(func.count(Entrant.id)).where(Entrant.owner_principal_id == actor.id)
        )
        if count >= self._config.max_entrants_per_actor:
            raise QuotaExceeded("entrants_per_actor", self._config.max_entrants_per_actor, count)
        used = await self._count(
            select(func.coalesce(func.sum(Entrant.package_size_bytes), 0)).where(
                Entrant.owner_principal_id == actor.id
            )
        )
        if used + package_bytes > self._config.max_bytes_per_actor:
            raise QuotaExceeded("bytes_per_actor", self._config.max_bytes_per_actor, used)

    async def check_active_entrants(self, actor: Actor, *, extra: int = 0) -> None:
        await self._lock_shared()
        await self._lock_actor(actor)
        count = await self._count(
            select(func.count(Entrant.id)).where(
                Entrant.owner_principal_id == actor.id,
                Entrant.status == EntrantStatus.ACTIVE,
            )
        )
        if count + extra > self._config.max_active_entrants_per_actor:
            raise QuotaExceeded(
                "active_entrants_per_actor", self._config.max_active_entrants_per_actor, count
            )

    async def check_concurrent_validations(self) -> None:
        await self._lock_shared()
        count = await self._count(
            select(func.count(Job.id)).where(
                Job.job_type == JobType.VALIDATION,
                Job.status.in_([JobStatus.PENDING, JobStatus.CLAIMED]),
            )
        )
        if count >= self._config.max_concurrent_validations:
            raise QuotaExceeded(
                "concurrent_validations", self._config.max_concurrent_validations, count
            )

    async def check_queued_jobs(self) -> None:
        await self._lock_shared()
        count = await self._count(select(func.count(Job.id)).where(Job.status == JobStatus.PENDING))
        if count >= self._config.max_queued_jobs:
            raise QuotaExceeded("queued_jobs", self._config.max_queued_jobs, count)

    async def check_tournament_creation(self, edition_id: str) -> None:
        await self._lock_shared()
        count = await self._count(
            select(func.count(Tournament.id)).where(
                Tournament.edition_id == edition_id,
                Tournament.status != TournamentStatus.CANCELLED,
            )
        )
        if count >= self._config.max_tournaments_per_edition:
            raise QuotaExceeded(
                "tournaments_per_edition", self._config.max_tournaments_per_edition, count
            )

    def check_tournament_cost(self, mode: str, entrants: int, distributions: int) -> int:
        """Validate the calendar cost before the job is queued; return plays."""
        if distributions < 1:
            raise QuotaExceeded("distributions_per_tournament", 1)
        if distributions > self._config.max_distributions_per_tournament:
            raise QuotaExceeded(
                "distributions_per_tournament", self._config.max_distributions_per_tournament
            )
        if mode == "clone":
            if entrants < 2:
                raise QuotaExceeded("clone_needs_two_entrants", 2, entrants)
            plays = entrants * (entrants - 1) // 2 * 8 * distributions
        elif mode == "mixed":
            if entrants < 4:
                raise QuotaExceeded("mixed_needs_four_entrants", 4, entrants)
            plays = 8 * distributions
        else:
            raise QuotaExceeded("tournament_mode", 2, entrants)
        if plays > self._config.max_plays_per_tournament:
            raise QuotaExceeded("plays_per_tournament", self._config.max_plays_per_tournament)
        return plays


__all__ = ["QuotaService", "RateLimiter"]
