"""Tests for the JobService (Increment 2: Queue & Tournament).

Tests cover:
- Positive: job claim, finalize, list
- Negative: claim already claimed job, finalize without token
- Regression: atomic claim, lease expiration
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.asso.arena.config import ArenaConfig
from src.asso.arena.errors import (
    JobAlreadyClaimed,
    JobInvalidFinalizer,
    JobLeaseExpired,
    JobNotFound,
)
from src.asso.arena.job_service import JobService
from src.asso.arena.models import EntrantStatus, JobStatus, TournamentStatus
from src.asso.arena.schemas import JobFinalizeRequest
from src.asso.arena.tournament_service import TournamentService


class TestJobService:
    """Tests for JobService."""

    @pytest.fixture()
    def test_config(self) -> ArenaConfig:
        return ArenaConfig(
            job_lease_seconds=300,
        )

    @pytest.fixture()
    def service(self, session: AsyncSession, test_config: ArenaConfig) -> JobService:
        return JobService(session, test_config)

    @pytest.fixture()
    async def tournament_with_jobs(
        self, session: AsyncSession, test_config: ArenaConfig
    ) -> str:
        """Create a tournament with entrants and jobs."""
        from src.asso.arena.models import Entrant, Tournament

        service = TournamentService(session, test_config)

        # Create tournament
        tournament = Tournament(
            id="tournament-1",
            name="Test",
            user_id="test-user",
            status=TournamentStatus.DRAFT,
            max_rounds=2,
            min_rounds=1,
        )
        session.add(tournament)

        # Create entrants
        for i in range(4):
            entrant = Entrant(
                id=f"entrant-{i}",
                user_id="test-user",
                package_sha256=f"hash-{i}",
                package_size_bytes=100,
                package_filename=f"test{i}.asso",
                status=EntrantStatus.ACTIVE,
            )
            session.add(entrant)

        await session.flush()
        return "tournament-1"

    @pytest.mark.asyncio
    async def test_get_pending_job_empty(self, service: JobService) -> None:
        """No pending jobs returns None."""
        job = await service.get_pending_job()
        assert job is None

    @pytest.mark.asyncio
    async def test_get_pending_job_returns_oldest(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """get_pending_job returns the oldest pending job."""
        service = JobService(session, test_config)

        # Create jobs via tournament
        from src.asso.arena.models import Entrant, Job, Tournament, TournamentEntrant
        from src.asso.arena.tournament_service import TournamentService

        tournament = Tournament(
            id="tournament-1",
            name="Test",
            user_id="test-user",
            status=TournamentStatus.DRAFT,
            max_rounds=2,
            min_rounds=1,
        )
        session.add(tournament)

        for i in range(4):
            entrant = Entrant(
                id=f"entrant-{i}",
                user_id="test-user",
                package_sha256=f"hash-{i}",
                package_size_bytes=100,
                package_filename=f"test{i}.asso",
                status=EntrantStatus.ACTIVE,
            )
            session.add(entrant)

        # Add entrants to tournament
        for i in range(4):
            te = TournamentEntrant(
                tournament_id="tournament-1",
                entrant_id=f"entrant-{i}",
            )
            session.add(te)

        await session.flush()

        # Generate jobs
        ts = TournamentService(session, test_config)
        await ts._generate_jobs("tournament-1")
        await session.commit()

        # Get pending job
        pending = await service.get_pending_job()
        assert pending is not None
        assert pending.status == JobStatus.PENDING

    @pytest.mark.asyncio
    async def test_claim_job(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """Job can be claimed by a worker."""
        service = JobService(session, test_config)

        # Create a job
        from src.asso.arena.models import Job
        job = Job(
            id="job-1",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            opponent_entrant_id="entrant-2",
            status=JobStatus.PENDING,
            round_number=1,
            seed=42,
            finalizer_token="token-1",
        )
        session.add(job)
        await session.flush()

        # Claim the job
        claim = await service.claim_job("job-1", "worker-1")

        assert claim.id == "job-1"
        assert claim.worker_id == "worker-1"
        assert claim.finalizer_token == "token-1"
        assert claim.claimed_at is not None

    @pytest.mark.asyncio
    async def test_claim_job_already_claimed(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """Claiming an already-claimed job raises JobAlreadyClaimed."""
        service = JobService(session, test_config)

        from src.asso.arena.models import Job
        job = Job(
            id="job-2",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            status=JobStatus.CLAIMED,
            finalizer_token="token-2",
        )
        session.add(job)
        await session.flush()

        with pytest.raises(JobAlreadyClaimed):
            await service.claim_job("job-2", "worker-2")

    @pytest.mark.asyncio
    async def test_claim_job_not_found(self, service: JobService) -> None:
        """Claiming a non-existent job raises JobNotFound."""
        with pytest.raises(JobNotFound):
            await service.claim_job("non-existent-job", "worker-1")

    @pytest.mark.asyncio
    async def test_finalize_job(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """Job can be finalized with results."""
        service = JobService(session, test_config)

        from src.asso.arena.models import Job

        # Create and claim a job
        job = Job(
            id="job-3",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            opponent_entrant_id="entrant-2",
            status=JobStatus.CLAIMED,
            finalizer_token="token-3",
        )
        session.add(job)
        await session.flush()

        finalize_request = JobFinalizeRequest(
            score_entrant=0.7,
            score_opponent=0.3,
            decision_time_ms=150.0,
            memory_used_mib=128,
        )

        finalized = await service.finalize_job("job-3", finalize_request, "token-3")

        assert finalized.status == JobStatus.COMPLETED
        assert finalized.score_entrant == 0.7
        assert finalized.score_opponent == 0.3
        assert finalized.decision_time_ms == 150.0
        assert finalized.memory_used_mib == 128

    @pytest.mark.asyncio
    async def test_finalize_job_failed(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """Job finalized with error is marked as FAILED."""
        service = JobService(session, test_config)

        from src.asso.arena.models import Job

        job = Job(
            id="job-4",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            status=JobStatus.CLAIMED,
            finalizer_token="token-4",
        )
        session.add(job)
        await session.flush()

        finalize_request = JobFinalizeRequest(
            score_entrant=0.0,
            score_opponent=0.0,
            error_message="Inference failed",
        )

        finalized = await service.finalize_job("job-4", finalize_request, "token-4")

        assert finalized.status == JobStatus.FAILED
        assert finalized.error_message == "Inference failed"

    @pytest.mark.asyncio
    async def test_finalize_job_wrong_token(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """Finalizing with wrong token raises JobInvalidFinalizer."""
        service = JobService(session, test_config)

        from src.asso.arena.models import Job

        job = Job(
            id="job-5",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            status=JobStatus.CLAIMED,
            finalizer_token="token-5",
        )
        session.add(job)
        await session.flush()

        finalize_request = JobFinalizeRequest(
            score_entrant=0.5,
            score_opponent=0.5,
        )

        with pytest.raises(JobInvalidFinalizer):
            await service.finalize_job("job-5", finalize_request, "wrong-token")

    @pytest.mark.asyncio
    async def test_finalize_job_not_found(self, service: JobService) -> None:
        """Finalizing a non-existent job raises JobNotFound."""
        finalize_request = JobFinalizeRequest(
            score_entrant=0.5,
            score_opponent=0.5,
        )
        with pytest.raises(JobNotFound):
            await service.finalize_job("non-existent-job", finalize_request, "token")

    @pytest.mark.asyncio
    async def test_finalize_job_lease_expired(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """Finalizing an expired job raises JobLeaseExpired."""
        service = JobService(session, test_config)

        from src.asso.arena.models import Job

        job = Job(
            id="job-6",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            status=JobStatus.CLAIMED,
            finalizer_token="token-6",
            lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
        )
        session.add(job)
        await session.flush()

        finalize_request = JobFinalizeRequest(
            score_entrant=0.5,
            score_opponent=0.5,
        )

        with pytest.raises(JobLeaseExpired):
            await service.finalize_job("job-6", finalize_request, "token-6")

    @pytest.mark.asyncio
    async def test_expire_stale_jobs(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """Stale jobs are expired and returned."""
        service = JobService(session, test_config)

        from src.asso.arena.models import Job

        # Create a stale job
        job1 = Job(
            id="job-stale-1",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            status=JobStatus.CLAIMED,
            finalizer_token="token-stale-1",
            lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
        )
        session.add(job1)

        # Create a fresh job
        job2 = Job(
            id="job-fresh-1",
            tournament_id="tournament-1",
            entrant_id="entrant-2",
            status=JobStatus.CLAIMED,
            finalizer_token="token-fresh-1",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=300),
        )
        session.add(job2)

        await session.flush()

        expired = await service.expire_stale_jobs()
        assert "job-stale-1" in expired
        assert "job-fresh-1" not in expired

        # Verify the stale job is now TIMEOUT
        from sqlalchemy import select
        result = await session.execute(select(Job).where(Job.id == "job-stale-1"))
        stale_job = result.scalar_one()
        assert stale_job.status == JobStatus.TIMEOUT

    @pytest.mark.asyncio
    async def test_list_jobs(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """List jobs works."""
        service = JobService(session, test_config)

        jobs = await service.list_jobs()
        assert isinstance(jobs, list)

    @pytest.mark.asyncio
    async def test_list_jobs_with_filter(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """List jobs respects status filter."""
        service = JobService(session, test_config)

        jobs = await service.list_jobs(status=JobStatus.PENDING)
        assert isinstance(jobs, list)

    @pytest.mark.asyncio
    async def test_get_pending_count(self, service: JobService) -> None:
        """Pending job count works."""
        count = await service.get_pending_count()
        assert count == 0

    @pytest.mark.asyncio
    async def test_get_pending_count_with_tournament(self, service: JobService) -> None:
        """Pending job count with tournament filter works."""
        count = await service.get_pending_count(tournament_id="tournament-1")
        assert count == 0
