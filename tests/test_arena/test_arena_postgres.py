"""PostgreSQL integration: DB-clock leases, row locks, concurrent start, recovery.

Skipped unless ``ARENA_TEST_POSTGRES_URL`` points at a live database. These
are the checks the independent review asked to run on the real contract
(P11 step §5): concurrent start, expired lease, stale completion, rollback,
and the official crash windows around the ledger.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from asso.arena import execution
from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import Base, db_clock, dispose, get_engine, session_scope
from asso.arena.entrant_service import EntrantService
from asso.arena.errors import (
    JobLeaseExpired,
    LedgerDivergence,
    QuotaExceeded,
    SnapshotConflict,
)
from asso.arena.execution import RosterEntry, execute_tournament
from asso.arena.job_service import JobService
from asso.arena.migrate import main as migrate_main
from asso.arena.models import (
    Edition,
    EditionStatus,
    Entrant,
    ExecutionClass,
    Job,
    JobStatus,
    JobType,
    Role,
    Tournament,
    TournamentMode,
    TournamentStatus,
)
from asso.arena.runner import ArenaRunner
from asso.arena.tournament_service import TournamentService
from tests.runtime_support import demo_package
from tests.test_arena.conftest import POSTGRES_URL, make_config, record_test_freeze

pytestmark = [pytest.mark.asyncio, pytest.mark.arena_postgres]

ADMIN = Actor(id="admin-1", label="admin", role=Role.ADMIN, edition_id=None)


async def _aiter(data: bytes) -> AsyncIterator[bytes]:
    yield data


@pytest.fixture(scope="session")
def postgres_url() -> str:
    assert POSTGRES_URL is not None
    return POSTGRES_URL


def migrate_revisions(url: str) -> list[str]:
    """The committed revision identifiers (newest first)."""
    from alembic.script import ScriptDirectory

    from asso.arena.migrate import build_config

    config = build_config(url)
    script = ScriptDirectory.from_config(config)
    return [rev.revision for rev in script.walk_revisions()]


@pytest.fixture(scope="session")
def migrated_postgres(postgres_url: str) -> str:
    """Run the committed migrations against the test database once."""
    sync_url = postgres_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    os.environ["ARENA_DATABASE_URL"] = sync_url
    migrate_main(["downgrade", "base"])
    migrate_main(["upgrade", "head"])
    return postgres_url


async def _reset_tables(config: ArenaConfig) -> None:
    """Give every test a clean PostgreSQL state (the SQLite fixture is per-test).

    The shared test database persists across tests; a leftover PENDING job or
    entrant would otherwise change global quota counts and which job the next
    claim picks (CI PostgreSQL job of `bf66c42`).
    """
    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    engine = get_engine(config.database_url)
    async with engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        await connection.execute(text("INSERT INTO quota_locks (key, seq) VALUES ('shared', 0)"))


@pytest_asyncio.fixture
async def pg_config(migrated_postgres: str, tmp_path: Path) -> AsyncIterator[ArenaConfig]:
    config = make_config(migrated_postgres, tmp_path / "storage", runner_poll_interval_seconds=0.01)
    await _reset_tables(config)
    yield config
    # Every test gets its own event loop: the cached asyncpg engine (and its
    # pooled connections) must be disposed inside that loop, otherwise the
    # next test reuses connections bound to a closed loop ("Event loop is
    # closed", CI PostgreSQL job of `bf66c42`).
    await dispose(config.database_url)


@pytest_asyncio.fixture
async def pg_edition(pg_config: ArenaConfig) -> AsyncIterator[str]:
    edition = Edition(
        id=str(uuid.uuid4()), name=f"pg-edition-{uuid.uuid4()}", status=EditionStatus.ACTIVE
    )
    async with session_scope(pg_config.database_url) as session:
        session.add(edition)
        await session.flush()
        edition_id = edition.id
    # Official admission needs the recorded ADR-0012 freeze provenance.
    await record_test_freeze(pg_config.database_url)
    yield edition_id


class TestMigration:
    async def test_head_is_a_committed_revision(self, migrated_postgres: str) -> None:
        revisions = migrate_revisions(migrated_postgres)
        assert revisions, "at least one committed migration is required"
        assert any("arena" in rev for rev in revisions)


class TestLeases:
    async def test_db_clock_is_authoritative(self, pg_config: ArenaConfig) -> None:
        async with session_scope(pg_config.database_url) as session:
            clock = await db_clock(session)
        assert clock.tzinfo is not None

    async def test_concurrent_claims_yield_one_winner(self, pg_config: ArenaConfig) -> None:
        async with session_scope(pg_config.database_url) as session:
            job = await JobService(session, pg_config).enqueue(
                actor=ADMIN,
                job_type=JobType.VALIDATION,
                entity_id="entity",
                snapshot_digest="a" * 64,
            )
            job_id = job.id
        winners: list[str] = []

        async def claim(worker: str) -> None:
            async with session_scope(pg_config.database_url) as session:
                claimed = await JobService(session, pg_config).claim_next(worker_id=worker)
                if claimed is not None:
                    winners.append(claimed.job_id)

        await asyncio.gather(*(claim(f"w{i}") for i in range(8)))
        assert winners == [job_id]

    async def test_expired_lease_requeues_and_old_token_loses(self, pg_config: ArenaConfig) -> None:
        async with session_scope(pg_config.database_url) as session:
            job = await JobService(session, pg_config).enqueue(
                actor=ADMIN,
                job_type=JobType.VALIDATION,
                entity_id="entity-2",
                snapshot_digest="b" * 64,
            )
            job_id = job.id
        async with session_scope(pg_config.database_url) as session:
            old = await JobService(session, pg_config).claim_next(worker_id="w1")
            assert old is not None and old.job_id == job_id
            assert old is not None
        async with session_scope(pg_config.database_url) as session:
            now = await db_clock(session)
            await session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(lease_expires_at=now - timedelta(seconds=1))
            )
        async with session_scope(pg_config.database_url) as session:
            expired = await JobService(session, pg_config).expire_stale()
            assert [job.id for job in expired] == [job_id]
        async with session_scope(pg_config.database_url) as session:
            new = await JobService(session, pg_config).claim_next(worker_id="w2")
            assert new is not None and new.job_id == job_id
            assert new is not None
        async with session_scope(pg_config.database_url) as session:
            with pytest.raises(JobLeaseExpired):
                await JobService(session, pg_config).finalize(
                    job_id=job_id, lease_token=old.lease_token, status=JobStatus.COMPLETED
                )
        async with session_scope(pg_config.database_url) as session:
            await JobService(session, pg_config).finalize(
                job_id=job_id, lease_token=new.lease_token, status=JobStatus.COMPLETED
            )
        async with session_scope(pg_config.database_url) as session:
            stored = await session.get(Job, job_id)
            assert stored is not None and stored.status == JobStatus.COMPLETED


class TestConcurrentStart:
    async def test_concurrent_start_creates_one_job(
        self, pg_config: ArenaConfig, pg_edition: str
    ) -> None:
        entrant_ids = []
        async with session_scope(pg_config.database_url) as session:
            entrants = EntrantService(session, pg_config)
            tournaments = TournamentService(session, pg_config)
            for index in range(2):
                entrant, _ = await entrants.ingest(
                    actor=ADMIN,
                    edition_id=pg_edition,
                    label=f"pg-{index}",
                    stream=_aiter(demo_package(800 + index)),
                )
                await entrants.apply_validation_result(
                    actor=ADMIN, entrant_id=entrant.id, valid=True, manifest={"name": entrant.label}
                )
                entrant_ids.append(entrant.id)
            tournament = await tournaments.create(
                actor=ADMIN,
                edition_id=pg_edition,
                name="pg-start",
                mode=TournamentMode.CLONE,
                distributions=1,
            )
            for entrant_id in entrant_ids:
                await tournaments.add_entrant(
                    actor=ADMIN, tournament_id=tournament.id, entrant_id=entrant_id
                )
            tournament_id = tournament.id

        outcomes: list[str] = []

        async def start() -> None:
            async with session_scope(pg_config.database_url) as session:
                try:
                    _, job = await TournamentService(session, pg_config).start(
                        actor=ADMIN, tournament_id=tournament_id
                    )
                    outcomes.append(job.id)
                except SnapshotConflict:
                    outcomes.append("conflict")

        await asyncio.gather(*(start() for _ in range(5)))
        async with session_scope(pg_config.database_url) as session:
            jobs = (
                (await session.execute(select(Job).where(Job.entity_id == tournament_id)))
                .scalars()
                .all()
            )
        assert len(jobs) == 1
        assert len(set(outcomes)) == 1  # every caller saw the same job


class TestOfficialRecovery:
    async def _register(
        self, config: ArenaConfig, edition_id: str, base: int
    ) -> tuple[list[RosterEntry], dict[str, bytes]]:
        async def _run() -> tuple[list[RosterEntry], dict[str, bytes]]:
            roster: list[RosterEntry] = []
            packages: dict[str, bytes] = {}
            async with session_scope(config.database_url) as session:
                entrants = EntrantService(session, config)
                for index in range(2):
                    data = demo_package(base + index)
                    entrant, _ = await entrants.ingest(
                        actor=ADMIN,
                        edition_id=edition_id,
                        label=f"official-{base + index}",
                        stream=_aiter(data),
                    )
                    await entrants.apply_validation_result(
                        actor=ADMIN,
                        entrant_id=entrant.id,
                        valid=True,
                        manifest={"name": entrant.label},
                    )
                    # Test bookkeeping: bypassing the runner would otherwise
                    # leave this validation PENDING and consume the shared
                    # concurrent-validation quota in the same test.
                    jobs = (
                        (
                            await session.execute(
                                select(Job).where(
                                    Job.entity_id == entrant.id,
                                    Job.job_type == JobType.VALIDATION,
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for job in jobs:
                        job.status = JobStatus.COMPLETED
                    await session.flush()
                    roster.append(
                        RosterEntry(
                            entrant_id=entrant.id,
                            label=entrant.label,
                            package_sha256=entrant.package_sha256,
                        )
                    )
                    packages[entrant.id] = data
            return roster, packages

        return await _run()

    @pytest.fixture(autouse=True)
    def diagnose(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
        from tests.test_arena.conftest import LINUX

        if not LINUX:
            from asso.bench.runner import Entrant as BenchEntrant
            from asso.bench.runner import open_package_entrant as real_open

            def open_diagnostic(
                data: bytes, name: str, stack: ExitStack, **kwargs: Any
            ) -> BenchEntrant:
                kwargs.pop("isolation", None)
                return real_open(data, name, stack, isolation="diagnostic", **kwargs)

            monkeypatch.setattr(execution, "open_package_entrant", open_diagnostic)
        yield None

    async def test_restart_before_claim_generates_a_new_attempt(
        self, pg_config: ArenaConfig, pg_edition: str
    ) -> None:
        roster, packages = await self._register(pg_config, pg_edition, 810)
        outcome = await asyncio.to_thread(
            execute_tournament,
            mode=TournamentMode.CLONE,
            distributions=1,
            execution_class=ExecutionClass.OFFICIAL,
            roster=roster,
            packages=packages,
            sizing_reference="d" * 64,
            anchor=None,
            config=pg_config,
            edition_id=pg_edition,
        )
        assert outcome.new_anchor is not None
        head, seq = outcome.new_anchor
        # A restart with the matching anchor resumes from the recorded head.
        roster2, packages2 = await self._register(pg_config, pg_edition, 820)
        resumed = await asyncio.to_thread(
            execute_tournament,
            mode=TournamentMode.CLONE,
            distributions=1,
            execution_class=ExecutionClass.OFFICIAL,
            roster=roster2,
            packages=packages2,
            sizing_reference="d" * 64,
            anchor=(head, seq),
            config=pg_config,
            edition_id=pg_edition,
        )
        assert resumed.new_anchor is not None
        assert resumed.new_anchor[1] > seq

    async def test_restart_after_claim_never_repeats_the_holdout(
        self, pg_config: ArenaConfig, pg_edition: str
    ) -> None:
        roster, packages = await self._register(pg_config, pg_edition, 830)
        outcome = await asyncio.to_thread(
            execute_tournament,
            mode=TournamentMode.CLONE,
            distributions=1,
            execution_class=ExecutionClass.OFFICIAL,
            roster=roster,
            packages=packages,
            sizing_reference="e" * 64,
            anchor=None,
            config=pg_config,
            edition_id=pg_edition,
        )
        assert outcome.new_anchor is not None
        # The DB never received the anchor row (crash after the ledger write).
        with pytest.raises(LedgerDivergence):
            await asyncio.to_thread(
                execute_tournament,
                mode=TournamentMode.CLONE,
                distributions=1,
                execution_class=ExecutionClass.OFFICIAL,
                roster=roster,
                packages=packages,
                sizing_reference="e" * 64,
                anchor=("0" * 64, 0),
                config=pg_config,
                edition_id=pg_edition,
            )

    async def test_official_job_is_interrupted_not_requeued(
        self, pg_config: ArenaConfig, pg_edition: str
    ) -> None:
        from asso.bench.protocol import OFFICIAL_PROTOCOL_DIGEST

        roster, _packages = await self._register(pg_config, pg_edition, 840)
        async with session_scope(pg_config.database_url) as session:
            tournaments = TournamentService(session, pg_config)
            pilot = await tournaments.create(
                actor=ADMIN,
                edition_id=pg_edition,
                name="official-pilot",
                mode=TournamentMode.CLONE,
                distributions=1,
            )
            for entry in roster:
                await tournaments.add_entrant(
                    actor=ADMIN, tournament_id=pilot.id, entrant_id=entry.entrant_id
                )
            pilot.status = TournamentStatus.RUNNING
            await session.flush()
            pilot_job = await JobService(session, pg_config).enqueue(
                actor=ADMIN,
                job_type=JobType.TOURNAMENT,
                entity_id=pilot.id,
                snapshot_digest="c" * 64,
                edition_id=pg_edition,
                tournament_id=pilot.id,
            )
            pilot_report = {
                "mode": "clone",
                "namespace": "development",
                "protocol_digest": OFFICIAL_PROTOCOL_DIGEST,
                "results_digest": "d" * 64,
                "entrants": [
                    {"name": entry.label, "sha256": entry.package_sha256} for entry in roster
                ],
            }
            await tournaments.complete(
                actor=ADMIN,
                tournament=pilot,
                job=pilot_job,
                report_payload=pilot_report,
                verification={"numerical": "recomputed", "certified": False},
            )
            pilot_job.status = JobStatus.COMPLETED
            await session.flush()
            tournament = await tournaments.create(
                actor=ADMIN,
                edition_id=pg_edition,
                name="official-recovery",
                mode=TournamentMode.CLONE,
                distributions=1,
                execution_class=ExecutionClass.OFFICIAL,
                sizing_reference="d" * 64,
            )
            for entry in roster:
                await tournaments.add_entrant(
                    actor=ADMIN, tournament_id=tournament.id, entrant_id=entry.entrant_id
                )
            started, job = await tournaments.start(actor=ADMIN, tournament_id=tournament.id)
            tournament_id = started.id
            job_id = job.id
        runner = ArenaRunner(pg_config)
        claim = await runner._claim_any()  # simulate a crash while claimed
        assert claim is not None and claim.job_id == job_id
        async with session_scope(pg_config.database_url) as session:
            now = await db_clock(session)
            await session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(lease_expires_at=now - timedelta(seconds=1))
            )
        async with session_scope(pg_config.database_url) as session:
            await JobService(session, pg_config).expire_stale()
        async with session_scope(pg_config.database_url) as session:
            stored = await session.get(Job, job_id)
            tournament_row = await session.get(Tournament, tournament_id)
        assert stored is not None and stored.status == JobStatus.INTERRUPTED
        assert tournament_row is not None
        assert tournament_row.execution_class == ExecutionClass.OFFICIAL
        assert tournament_row.status == TournamentStatus.RUNNING

    async def test_report_and_state_commit_together(
        self, pg_config: ArenaConfig, pg_edition: str
    ) -> None:
        """A rollback in the finalize transaction leaves no report behind."""
        roster, packages = await self._register(pg_config, pg_edition, 850)
        async with session_scope(pg_config.database_url) as session:
            tournaments = TournamentService(session, pg_config)
            tournament = await tournaments.create(
                actor=ADMIN,
                edition_id=pg_edition,
                name="rollback",
                mode=TournamentMode.CLONE,
                distributions=1,
            )
            for entry in roster:
                await tournaments.add_entrant(
                    actor=ADMIN, tournament_id=tournament.id, entrant_id=entry.entrant_id
                )
            started, job = await tournaments.start(actor=ADMIN, tournament_id=tournament.id)
            tournament_id, job_id = started.id, job.id
        outcome = await asyncio.to_thread(
            execute_tournament,
            mode=TournamentMode.CLONE,
            distributions=1,
            execution_class=ExecutionClass.DEVELOPMENT,
            roster=roster,
            packages=packages,
            sizing_reference=None,
            anchor=None,
            config=pg_config,
            edition_id=pg_edition,
        )
        with pytest.raises(RuntimeError):
            async with session_scope(pg_config.database_url) as session:
                tournaments = TournamentService(session, pg_config)
                jobs = JobService(session, pg_config)
                tournament_row = await session.get(Tournament, tournament_id)
                assert tournament_row is not None
                await tournaments.complete(
                    actor=ADMIN,
                    tournament=tournament_row,
                    job=await jobs.get_job(job_id),
                    report_payload=outcome.report,
                    verification=outcome.verification,
                )
                raise RuntimeError("crash before commit")
        async with session_scope(pg_config.database_url) as session:
            tournaments = TournamentService(session, pg_config)
            assert await tournaments.get_report(tournament_id) is None
            row = await session.get(Tournament, tournament_id)
            assert row is not None and row.status == TournamentStatus.RUNNING

    async def test_reused_snapshot_job_is_unique(
        self, pg_config: ArenaConfig, pg_edition: str
    ) -> None:
        from sqlalchemy.exc import IntegrityError

        async with session_scope(pg_config.database_url) as session:
            service = JobService(session, pg_config)
            await service.enqueue(
                actor=ADMIN,
                job_type=JobType.VALIDATION,
                entity_id="unique-entity",
                snapshot_digest="9" * 64,
            )
        with pytest.raises(IntegrityError):
            async with session_scope(pg_config.database_url) as session:
                session.add(
                    Job(
                        job_type=JobType.VALIDATION,
                        entity_id="unique-entity",
                        snapshot_digest="9" * 64,
                    )
                )
                await session.flush()


class TestConcurrentQuotas:
    async def test_shared_quota_is_enforced_under_concurrency(
        self, pg_config: ArenaConfig, pg_edition: str
    ) -> None:
        """Two concurrent ingests with room for one: exactly one commits."""
        config = replace(pg_config, max_entrants_per_actor=1)
        outcomes: list[str] = []

        async def upload(seed: int) -> None:
            async with session_scope(config.database_url) as session:
                service = EntrantService(session, config)
                try:
                    await service.ingest(
                        actor=ADMIN,
                        edition_id=pg_edition,
                        label=f"shared-{seed}",
                        stream=_aiter(demo_package(900 + seed)),
                    )
                    outcomes.append("ok")
                except QuotaExceeded:
                    outcomes.append("quota")

        await asyncio.gather(upload(0), upload(1), upload(2))
        async with session_scope(config.database_url) as session:
            rows = (
                (await session.execute(select(Entrant).where(Entrant.edition_id == pg_edition)))
                .scalars()
                .all()
            )
        assert len(rows) == 1
        assert sorted(outcomes) == ["ok", "quota", "quota"]

    async def test_concurrent_validations_quota_holds(
        self, pg_config: ArenaConfig, pg_edition: str
    ) -> None:
        config = replace(pg_config, max_concurrent_validations=2)
        outcomes: list[str] = []

        async def upload(seed: int) -> None:
            async with session_scope(config.database_url) as session:
                service = EntrantService(session, config)
                try:
                    await service.ingest(
                        actor=ADMIN,
                        edition_id=pg_edition,
                        label=f"validations-{seed}",
                        stream=_aiter(demo_package(950 + seed)),
                    )
                    outcomes.append("ok")
                except QuotaExceeded:
                    outcomes.append("quota")

        await asyncio.gather(*(upload(index) for index in range(6)))
        async with session_scope(config.database_url) as session:
            pending = (
                (await session.execute(select(Job).where(Job.status == JobStatus.PENDING)))
                .scalars()
                .all()
            )
        assert len(pending) == 2
        assert outcomes.count("ok") == 2
        assert outcomes.count("quota") == 4


class TestConcurrentReaper:
    async def test_two_reapers_never_double_release(self, pg_config: ArenaConfig) -> None:
        async with session_scope(pg_config.database_url) as session:
            job = await JobService(session, pg_config).enqueue(
                actor=ADMIN,
                job_type=JobType.VALIDATION,
                entity_id="reaper-entity",
                snapshot_digest="7" * 64,
            )
            job_id = job.id
        async with session_scope(pg_config.database_url) as session:
            claimed = await JobService(session, pg_config).claim_next(worker_id="w1")
            assert claimed is not None and claimed.job_id == job_id
        async with session_scope(pg_config.database_url) as session:
            now = await db_clock(session)
            await session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(lease_expires_at=now - timedelta(seconds=1))
            )

        released: list[list[str]] = []

        async def reap() -> None:
            async with session_scope(pg_config.database_url) as session:
                changed = await JobService(session, pg_config).expire_stale()
                released.append([job.id for job in changed])

        await asyncio.gather(reap(), reap(), reap())
        flat = [job_id for batch in released for job_id in batch]
        assert flat == [job_id], released  # exactly one reaper saw it
        async with session_scope(pg_config.database_url) as session:
            stored = await session.get(Job, job_id)
        assert stored is not None
        assert stored.status == JobStatus.PENDING
        assert stored.attempts == 1

    async def test_concurrent_start_never_raises_the_unique_constraint(
        self, pg_config: ArenaConfig, pg_edition: str
    ) -> None:
        """Every concurrent caller gets the same job or a documented conflict."""
        roster_entrants: list[str] = []
        async with session_scope(pg_config.database_url) as session:
            entrants = EntrantService(session, pg_config)
            tournaments = TournamentService(session, pg_config)
            for index in range(2):
                entrant, _ = await entrants.ingest(
                    actor=ADMIN,
                    edition_id=pg_edition,
                    label=f"start-{index}",
                    stream=_aiter(demo_package(970 + index)),
                )
                await entrants.apply_validation_result(
                    actor=ADMIN, entrant_id=entrant.id, valid=True, manifest={"name": entrant.label}
                )
                roster_entrants.append(entrant.id)
            tournament = await tournaments.create(
                actor=ADMIN,
                edition_id=pg_edition,
                name="start-race",
                mode=TournamentMode.CLONE,
                distributions=1,
            )
            for entrant_id in roster_entrants:
                await tournaments.add_entrant(
                    actor=ADMIN, tournament_id=tournament.id, entrant_id=entrant_id
                )
            tournament_id = tournament.id

        job_ids: list[str] = []
        errors: list[str] = []

        async def start() -> None:
            async with session_scope(pg_config.database_url) as session:
                try:
                    _, job = await TournamentService(session, pg_config).start(
                        actor=ADMIN, tournament_id=tournament_id
                    )
                    job_ids.append(job.id)
                except IntegrityError as exc:  # must never escape the service
                    errors.append(str(exc))
                except SnapshotConflict:
                    errors.append("snapshot_conflict")

        await asyncio.gather(*(start() for _ in range(8)))
        assert errors == []
        assert len(set(job_ids)) == 1
        async with session_scope(pg_config.database_url) as session:
            jobs = (
                (await session.execute(select(Job).where(Job.entity_id == tournament_id)))
                .scalars()
                .all()
            )
        assert len(jobs) == 1
