"""Job service: queue management, atomic claim, and finalization (Increment 2).

Implements the job lifecycle:
  PENDING → CLAIMED → (COMPLETED | FAILED | TIMEOUT)

Uses atomic UPDATE ... WHERE status='PENDING' for lock-free claim
to avoid race conditions in distributed worker scenarios.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .config import ArenaConfig
from .errors import (
    JobAlreadyClaimed,
    JobInvalidFinalizer,
    JobLeaseExpired,
    JobNotFound,
)
from .models import Job, JobStatus
from .schemas import JobClaimResponse, JobFinalizeRequest

logger = logging.getLogger(__name__)


class JobService:
    """Manages job queue operations."""

    def __init__(self, session: AsyncSession, config: ArenaConfig) -> None:
        self._session = session
        self._config = config

    async def get_pending_job(
        self, tournament_id: str | None = None
    ) -> Job | None:
        """Get the oldest pending job, optionally filtered by tournament."""
        query = (
            select(Job)
            .where(Job.status == JobStatus.PENDING)
            .order_by(Job.created_at)
        )

        if tournament_id:
            query = query.where(Job.tournament_id == tournament_id)

        query = query.limit(1)
        result = await self._session.execute(query)
        return result.scalar_one_or_none()

    async def claim_job(
        self, job_id: str, worker_id: str
    ) -> JobClaimResponse:
        """Atomically claim a pending job for a worker.

        Returns the job with lease information. Raises if the job is
        not in PENDING status or has already been claimed.
        """
        # Atomic claim: UPDATE status only if still PENDING
        now = datetime.now(timezone.utc)
        lease_expires = now + timedelta(seconds=self._config.job_lease_seconds)

        result = await self._session.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == JobStatus.PENDING,
            )
            .values(
                status=JobStatus.CLAIMED,
                worker_id=worker_id,
                claimed_at=now,
                lease_expires_at=lease_expires,
            )
            .returning(Job)
        )
        job = result.scalar_one_or_none()

        if not job:
            # Job was already claimed or doesn't exist
            existing = await self._session.execute(
                select(Job).where(Job.id == job_id)
            )
            existing_job = existing.scalar_one_or_none()
            if not existing_job:
                raise JobNotFound(job_id)
            if existing_job.status == JobStatus.CLAIMED:
                raise JobAlreadyClaimed(job_id)
            raise JobNotFound(job_id)

        await self._session.flush()

        return JobClaimResponse(
            id=job.id,
            tournament_id=job.tournament_id,
            entrant_id=job.entrant_id,
            opponent_entrant_id=job.opponent_entrant_id,
            round_number=job.round_number,
            seed=job.seed,
            worker_id=worker_id,
            finalizer_token=job.finalizer_token,
            claimed_at=job.claimed_at or now,
        )

    async def finalize_job(
        self,
        job_id: str,
        request: JobFinalizeRequest,
        finalizer_token: str,
    ) -> Job:
        """Finalize a job with results.

        Uses the finalizer token to prevent race conditions: only the
        worker that claimed the job can finalize it.
        """
        job = await self._get_job(job_id)

        # Check lease expiration
        if job.lease_expires_at and job.lease_expires_at < datetime.now(timezone.utc):
            raise JobLeaseExpired(job_id)

        # Check finalizer token (prevents race conditions)
        if job.finalizer_token != finalizer_token:
            raise JobInvalidFinalizer(job_id)

        # Update job results
        job.status = JobStatus.COMPLETED if request.error_message is None else JobStatus.FAILED
        job.score_entrant = request.score_entrant
        job.score_opponent = request.score_opponent
        job.decision_time_ms = request.decision_time_ms
        job.memory_used_mib = request.memory_used_mib
        job.error_message = request.error_message

        await self._session.flush()
        return job

    async def expire_stale_jobs(self) -> list[str]:
        """Expire jobs whose lease has expired but haven't been finalized.

        Returns list of expired job IDs.
        """
        now = datetime.now(timezone.utc)

        result = await self._session.execute(
            select(Job.id)
            .where(
                Job.status == JobStatus.CLAIMED,
                Job.lease_expires_at < now,
            )
        )
        expired_ids = [row[0] for row in result.all()]

        if expired_ids:
            await self._session.execute(
                update(Job)
                .where(Job.id.in_(expired_ids))
                .values(status=JobStatus.TIMEOUT, worker_id=None, claimed_at=None)
            )
            await self._session.flush()

        return expired_ids

    async def get_job(self, job_id: str) -> Job:
        """Get a job by ID."""
        return await self._get_job(job_id)

    async def list_jobs(
        self,
        tournament_id: str | None = None,
        status: JobStatus | None = None,
        limit: int = 100,
    ) -> list[Job]:
        """List jobs with optional filters."""
        query = select(Job).order_by(Job.created_at.desc())

        if tournament_id:
            query = query.where(Job.tournament_id == tournament_id)
        if status:
            query = query.where(Job.status == status)

        query = query.limit(limit)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def _get_job(self, job_id: str) -> Job:
        """Get a job by ID, raising JobNotFound if missing."""
        result = await self._session.execute(
            select(Job).where(Job.id == job_id)
        )
        job = result.scalar_one_or_none()
        if not job:
            raise JobNotFound(job_id)
        return job

    async def get_pending_count(self, tournament_id: str | None = None) -> int:
        """Get count of pending jobs."""
        query = select(Job.id).where(Job.status == JobStatus.PENDING)
        if tournament_id:
            query = query.where(Job.tournament_id == tournament_id)

        result = await self._session.execute(query)
        return len(result.all())
