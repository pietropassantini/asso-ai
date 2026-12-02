"""Persistent job queue: atomic claim, DB-clock leases, conditional finalize.

Contract (ADR-0013 / P11 step §3):

- One job per validation or whole tournament, unique on
  ``(job_type, entity_id, snapshot_digest)``.
- Claim is an atomic conditional UPDATE with a one-time lease token; the
  caller **commits before any computation** (the runner does).
- Heartbeat and finalization are conditional on the lease token and on the
  lease not having expired (DB clock).
- Expired leases requeue the whole job a finite number of times for
  validation/development work; official jobs never re-run automatically
  (the holdout claim is consumed) and land in ``interrupted``.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, not_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .audit import AuditService
from .auth import Actor
from .config import ArenaConfig
from .database import db_clock
from .errors import JobAlreadyFinalized, JobLeaseExpired, JobNotFound
from .models import ExecutionClass, Job, JobStatus, JobType, Tournament

_FINALIZED = (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.INTERRUPTED, JobStatus.CANCELLED)


@dataclass(frozen=True)
class ClaimedJob:
    """A job claim handed to the runner after commit."""

    job_id: str
    job_type: JobType
    entity_id: str
    snapshot_digest: str
    lease_token: str
    lease_expires_at: datetime
    attempts: int


class JobService:
    def __init__(self, session: AsyncSession, config: ArenaConfig) -> None:
        self._session = session
        self._config = config
        self._audit = AuditService(session)

    async def enqueue(
        self,
        *,
        actor: Actor,
        job_type: JobType,
        entity_id: str,
        snapshot_digest: str,
        edition_id: str | None = None,
        tournament_id: str | None = None,
    ) -> Job:
        """Idempotently enqueue a job (the unique constraint decides).

        Concurrent callers race on ``(job_type, entity_id, snapshot_digest)``:
        the insert runs inside a savepoint, so the loser of the race rolls back
        only its own insert and then returns the winner's job instead of
        raising ``IntegrityError`` out of the caller's transaction.
        """
        existing = await self._find(job_type, entity_id, snapshot_digest)
        if existing is not None:
            return existing
        job = Job(
            id=str(uuid.uuid4()),
            job_type=job_type,
            entity_id=entity_id,
            snapshot_digest=snapshot_digest,
            status=JobStatus.PENDING,
            tournament_id=tournament_id,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(job)
                await self._session.flush()
        except IntegrityError:
            winner = await self._find(job_type, entity_id, snapshot_digest)
            if winner is None:  # pragma: no cover - the unique index always has a row
                raise
            return winner
        await self._audit.record(
            actor=actor,
            action="job.enqueue",
            resource_type="job",
            resource_id=job.id,
            edition_id=edition_id,
            detail={"job_type": job_type.value, "entity_id": entity_id},
        )
        return job

    async def claim_next(
        self, *, worker_id: str, job_type: JobType | None = None
    ) -> ClaimedJob | None:
        """Atomically claim the oldest pending job (lease token, DB clock).

        The conditional UPDATE guarantees exactly one claimant even with
        concurrent runners (row lock on PostgreSQL; single writer on SQLite).
        """
        now = await db_clock(self._session)
        expires = now + timedelta(seconds=self._config.job_lease_seconds)
        sub = (
            select(Job.id)
            .where(Job.status == JobStatus.PENDING)
            .order_by(Job.created_at, Job.id)
            .limit(1)
        )
        if job_type is not None:
            sub = sub.where(Job.job_type == job_type)
        result = await self._session.execute(
            update(Job)
            .where(Job.id.in_(sub))
            .values(
                status=JobStatus.CLAIMED,
                worker_id=worker_id,
                lease_token=secrets.token_hex(32),
                lease_expires_at=expires,
                attempts=Job.attempts + 1,
            )
            .returning(
                Job.id,
                Job.job_type,
                Job.entity_id,
                Job.snapshot_digest,
                Job.lease_token,
                Job.lease_expires_at,
                Job.attempts,
            )
        )
        row = result.one_or_none()
        if row is None:
            return None
        return ClaimedJob(
            job_id=row.id,
            job_type=row.job_type,
            entity_id=row.entity_id,
            snapshot_digest=row.snapshot_digest,
            lease_token=row.lease_token,
            lease_expires_at=row.lease_expires_at,
            attempts=row.attempts,
        )

    async def heartbeat(self, job_id: str, lease_token: str) -> bool:
        """Extend the lease of a live claim; false when the claim is stale."""
        now = await db_clock(self._session)
        expires = now + timedelta(seconds=self._config.job_lease_seconds)
        result = await self._session.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.lease_token == lease_token,
                Job.status == JobStatus.CLAIMED,
                Job.lease_expires_at >= now,
            )
            .values(lease_expires_at=expires)
            .execution_options(synchronize_session=False)
            .returning(Job.id)
        )
        return result.first() is not None

    async def finalize(
        self,
        *,
        job_id: str,
        lease_token: str,
        status: JobStatus,
        error: str | None = None,
        audit: dict[str, object] | None = None,
        actor: Actor | None = None,
    ) -> Job:
        """Conditionally finalize a claimed job (lease token + validity).

        The caller commits — report rows, state changes and audit written on
        this session become durable in the same transaction.
        """
        now = await db_clock(self._session)
        # One conditional UPDATE: the row lock plus the predicate make a
        # concurrent or superseded finalize a no-op (no read-then-write race).
        result = await self._session.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.lease_token == lease_token,
                Job.status == JobStatus.CLAIMED,
                Job.lease_expires_at >= now,
            )
            .values(
                status=status,
                last_error=error,
                completed_at=now,
                lease_token=None,
                lease_expires_at=None,
            )
            .execution_options(synchronize_session=False)
            .returning(Job.worker_id)
        )
        row = result.first()
        job = await self.get_job(job_id)
        if row is None:
            if job.status in _FINALIZED:
                raise JobAlreadyFinalized(job_id)
            raise JobLeaseExpired(job_id)
        worker_id = row.worker_id
        await self._session.refresh(job)
        edition: str | None = None
        if audit is not None:
            raw_edition = audit.get("edition_id")
            if isinstance(raw_edition, str):
                edition = raw_edition
        await self._audit.record(
            actor=actor or Actor.system_runner(worker_id or "runner"),
            action=f"job.finalize.{status.value}",
            resource_type="job",
            resource_id=job_id,
            edition_id=edition,
            outcome="success" if status == JobStatus.COMPLETED else "failure",
            detail=dict(audit or {}),
        )
        return job

    async def expire_stale(self) -> list[Job]:
        """Handle claims whose lease expired: requeue or interrupt.

        Non-official jobs requeue whole (attempts are capped); an official
        job whose claim may be consumed never re-runs automatically — it
        becomes ``interrupted`` and needs operator reconciliation
        (ADR-0013: the holdout claim is permanent).
        """
        now = await db_clock(self._session)
        official_tournaments = select(Tournament.id).where(
            Tournament.execution_class == ExecutionClass.OFFICIAL
        )
        exhausted = or_(
            Job.attempts > self._config.max_requeue_attempts,
            and_(
                Job.job_type == JobType.TOURNAMENT,
                Job.tournament_id.in_(official_tournaments),
            ),
        )
        released: dict[str, Any] = {
            "lease_token": None,
            "worker_id": None,
            "lease_expires_at": None,
        }
        interrupted = await self._release_stale(now, JobStatus.INTERRUPTED, exhausted, released)
        requeued = await self._release_stale(now, JobStatus.PENDING, not_(exhausted), released)
        changed = interrupted + requeued
        for job in changed:
            await self._audit.record(
                actor=Actor.system_runner("reaper"),
                action="job.lease_expired",
                resource_type="job",
                resource_id=job.id,
                outcome="failure",
                detail={"attempts": job.attempts, "status": job.status.value},
            )
        return changed

    async def _release_stale(
        self,
        now: datetime,
        status: JobStatus,
        predicate: Any,
        values: dict[str, Any],
    ) -> list[Job]:
        """One conditional UPDATE for one expired-lease outcome.

        The predicate includes ``status = CLAIMED`` and the expired lease, so
        two concurrent reapers never touch the same row twice: the loser's
        UPDATE matches nothing.
        """
        result = await self._session.execute(
            update(Job)
            .where(
                Job.status == JobStatus.CLAIMED,
                Job.lease_expires_at.is_not(None),
                Job.lease_expires_at < now,
                predicate,
            )
            .values(status=status, **values)
            .execution_options(synchronize_session=False)
            .returning(Job.id)
        )
        ids = [row.id for row in result]
        if not ids:
            return []
        rows = await self._session.execute(select(Job).where(Job.id.in_(ids)))
        return list(rows.scalars().all())

    async def get_job(self, job_id: str) -> Job:
        result = await self._session.execute(select(Job).where(Job.id == job_id))
        job = result.scalar_one_or_none()
        if job is None:
            raise JobNotFound(job_id)
        return job

    async def find_job(self, job_type: JobType, entity_id: str, snapshot_digest: str) -> Job | None:
        return await self._find(job_type, entity_id, snapshot_digest)

    async def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        job_type: JobType | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        query = select(Job).order_by(Job.created_at, Job.id)
        count_query = select(func.count(Job.id))
        if status is not None:
            query = query.where(Job.status == status)
            count_query = count_query.where(Job.status == status)
        if job_type is not None:
            query = query.where(Job.job_type == job_type)
            count_query = count_query.where(Job.job_type == job_type)
        jobs = list((await self._session.execute(query.limit(limit).offset(offset))).scalars())
        total = int((await self._session.execute(count_query)).scalar_one())
        return jobs, total

    async def _find(self, job_type: JobType, entity_id: str, snapshot_digest: str) -> Job | None:
        result = await self._session.execute(
            select(Job).where(
                Job.job_type == job_type,
                Job.entity_id == entity_id,
                Job.snapshot_digest == snapshot_digest,
            )
        )
        return result.scalar_one_or_none()


__all__ = ["ClaimedJob", "JobService"]
