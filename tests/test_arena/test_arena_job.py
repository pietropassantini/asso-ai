"""Persistent queue: atomic claim, DB-clock leases, conditional finalize."""

from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import db_clock, session_scope
from asso.arena.errors import JobAlreadyFinalized, JobLeaseExpired
from asso.arena.job_service import JobService
from asso.arena.models import Job, JobStatus, JobType, Role

pytestmark = pytest.mark.asyncio

ADMIN = Actor(id="admin-1", label="admin", role=Role.ADMIN, edition_id=None)


async def _enqueue(config: ArenaConfig, digest: str = "a" * 64, entity: str = "entity-1") -> str:
    async with session_scope(config.database_url) as session:
        service = JobService(session, config)
        job = await service.enqueue(
            actor=ADMIN,
            job_type=JobType.VALIDATION,
            entity_id=entity,
            snapshot_digest=digest,
        )
        return job.id


class TestEnqueue:
    async def test_enqueue_is_idempotent_per_snapshot(self, config: ArenaConfig) -> None:
        first = await _enqueue(config)
        second = await _enqueue(config)
        assert first == second

    async def test_unique_constraint_is_in_the_schema(self, config: ArenaConfig) -> None:
        names = {c.name for c in Job.__table__.constraints if c.name}  # type: ignore[attr-defined]
        assert "uq_jobs_type_entity_snapshot" in names

    async def test_different_snapshot_creates_another_job(self, config: ArenaConfig) -> None:
        first = await _enqueue(config, digest="b" * 64)
        second = await _enqueue(config, digest="c" * 64)
        assert first != second


class TestClaim:
    async def test_claim_assigns_a_lease_and_token(self, config: ArenaConfig) -> None:
        job_id = await _enqueue(config)
        async with session_scope(config.database_url) as session:
            claim = await JobService(session, config).claim_next(worker_id="w1")
            assert claim is not None
            assert claim.job_id == job_id
            assert len(claim.lease_token) == 64
            assert claim.attempts == 1
            assert claim.lease_expires_at is not None
        async with session_scope(config.database_url) as session:
            job = await session.get(Job, job_id)
            assert job is not None
            assert job.status == JobStatus.CLAIMED
            assert job.worker_id == "w1"

    async def test_second_claim_gets_nothing(self, config: ArenaConfig) -> None:
        await _enqueue(config)
        async with session_scope(config.database_url) as session:
            first = await JobService(session, config).claim_next(worker_id="w1")
        assert first is not None
        async with session_scope(config.database_url) as session:
            second = await JobService(session, config).claim_next(worker_id="w2")
        assert second is None

    async def test_concurrent_claims_yield_one_winner(self, config: ArenaConfig) -> None:
        import asyncio

        await _enqueue(config)
        results: list[str | None] = []

        async def claim(worker: str) -> None:
            async with session_scope(config.database_url) as session:
                claim_obj = await JobService(session, config).claim_next(worker_id=worker)
                results.append(None if claim_obj is None else claim_obj.job_id)

        await asyncio.gather(*(claim(f"w{i}") for i in range(4)))
        assert len([r for r in results if r]) == 1


class TestLease:
    async def test_expired_lease_cannot_finalize(self, config: ArenaConfig) -> None:
        job_id = await _enqueue(config)
        async with session_scope(config.database_url) as session:
            claim = await JobService(session, config).claim_next(worker_id="w1")
        assert claim is not None
        async with session_scope(config.database_url) as session:
            now = await db_clock(session)
            await session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(lease_expires_at=now - timedelta(seconds=1))
            )
        async with session_scope(config.database_url) as session:
            with pytest.raises(JobLeaseExpired):
                await JobService(session, config).finalize(
                    job_id=job_id,
                    lease_token=claim.lease_token,
                    status=JobStatus.COMPLETED,
                )

    async def test_wrong_token_cannot_finalize(self, config: ArenaConfig) -> None:
        job_id = await _enqueue(config)
        async with session_scope(config.database_url) as session:
            await JobService(session, config).claim_next(worker_id="w1")
        async with session_scope(config.database_url) as session:
            with pytest.raises(JobLeaseExpired):
                await JobService(session, config).finalize(
                    job_id=job_id,
                    lease_token="0" * 64,
                    status=JobStatus.COMPLETED,
                )

    async def test_stale_completion_is_rejected(self, config: ArenaConfig) -> None:
        """A superseded attempt (new token) can never overwrite the new one."""
        job_id = await _enqueue(config)
        async with session_scope(config.database_url) as session:
            old = await JobService(session, config).claim_next(worker_id="w1")
        assert old is not None
        # Lease expires and the job is requeued, then claimed by another worker.
        async with session_scope(config.database_url) as session:
            now = await db_clock(session)
            await session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(lease_expires_at=now - timedelta(seconds=1))
            )
        async with session_scope(config.database_url) as session:
            expired = await JobService(session, config).expire_stale()
            assert [job.id for job in expired] == [job_id]
        async with session_scope(config.database_url) as session:
            new = await JobService(session, config).claim_next(worker_id="w2")
        assert new is not None and new.lease_token != old.lease_token
        async with session_scope(config.database_url) as session:
            with pytest.raises(JobLeaseExpired):
                await JobService(session, config).finalize(
                    job_id=job_id,
                    lease_token=old.lease_token,
                    status=JobStatus.COMPLETED,
                )
        async with session_scope(config.database_url) as session:
            await JobService(session, config).finalize(
                job_id=job_id, lease_token=new.lease_token, status=JobStatus.COMPLETED
            )
        async with session_scope(config.database_url) as session:
            job = await session.get(Job, job_id)
            assert job is not None and job.status == JobStatus.COMPLETED

    async def test_double_finalize_is_rejected(self, config: ArenaConfig) -> None:
        job_id = await _enqueue(config)
        async with session_scope(config.database_url) as session:
            claim = await JobService(session, config).claim_next(worker_id="w1")
            assert claim is not None
            await JobService(session, config).finalize(
                job_id=job_id, lease_token=claim.lease_token, status=JobStatus.COMPLETED
            )
        async with session_scope(config.database_url) as session:
            with pytest.raises(JobAlreadyFinalized):
                await JobService(session, config).finalize(
                    job_id=job_id, lease_token=claim.lease_token, status=JobStatus.COMPLETED
                )

    async def test_heartbeat_extends_only_a_live_lease(self, config: ArenaConfig) -> None:
        job_id = await _enqueue(config)
        async with session_scope(config.database_url) as session:
            claim = await JobService(session, config).claim_next(worker_id="w1")
            assert claim is not None
            assert await JobService(session, config).heartbeat(job_id, claim.lease_token)
            assert not await JobService(session, config).heartbeat(job_id, "0" * 64)

    async def test_requeue_is_finite(self, config: ArenaConfig) -> None:
        """After max_requeue_attempts the job stops being retried."""
        job_id = await _enqueue(config)
        for _ in range(config.max_requeue_attempts + 3):
            async with session_scope(config.database_url) as session:
                await JobService(session, config).claim_next(worker_id="w1")
            async with session_scope(config.database_url) as session:
                now = await db_clock(session)
                await session.execute(
                    update(Job)
                    .where(Job.id == job_id)
                    .values(lease_expires_at=now - timedelta(seconds=1))
                )
            async with session_scope(config.database_url) as session:
                await JobService(session, config).expire_stale()
        async with session_scope(config.database_url) as session:
            job = await session.get(Job, job_id)
            assert job is not None
            assert job.status == JobStatus.INTERRUPTED
            assert job.attempts == config.max_requeue_attempts + 1

    async def test_rollback_keeps_the_job_claimed(self, config: ArenaConfig) -> None:
        """A rolled-back finalize leaves the claim (and its lease) intact."""
        job_id = await _enqueue(config)
        async with session_scope(config.database_url) as session:
            claim = await JobService(session, config).claim_next(worker_id="w1")
            assert claim is not None
        with pytest.raises(RuntimeError):
            async with session_scope(config.database_url) as session:
                service = JobService(session, config)
                await service.finalize(
                    job_id=job_id,
                    lease_token=claim.lease_token,
                    status=JobStatus.COMPLETED,
                )
                raise RuntimeError("crash before commit")
        async with session_scope(config.database_url) as session:
            job = await session.get(Job, job_id)
            assert job is not None
            assert job.status == JobStatus.CLAIMED
            assert job.completed_at is None
            assert job.lease_token == claim.lease_token

    async def test_no_lease_token_is_exposed_by_the_api(
        self, client: AsyncClient, principals: dict[str, str]
    ) -> None:
        response = await client.get(
            "/api/v1/jobs", headers={"Authorization": f"Bearer {principals['admin']}"}
        )
        assert response.status_code == 200
        assert "lease_token" not in response.text
        assert "finalizer_token" not in response.text


class TestQueueOrdering:
    async def test_oldest_pending_first(self, config: ArenaConfig) -> None:
        first = await _enqueue(config, digest="1" * 64, entity="e1")
        second = await _enqueue(config, digest="2" * 64, entity="e2")
        async with session_scope(config.database_url) as session:
            claim = await JobService(session, config).claim_next(worker_id="w1")
            assert claim is not None
            assert claim.job_id == first
        async with session_scope(config.database_url) as session:
            claim = await JobService(session, config).claim_next(worker_id="w1")
            assert claim is not None
            assert claim.job_id == second
        async with session_scope(config.database_url) as session:
            jobs = (await session.execute(select(Job))).scalars().all()
        assert len(jobs) == 2
