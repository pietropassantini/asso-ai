"""Real execution (synchronous path): P10 scheduling, real plays, official ledger.

These tests exercise the actual play path (engine + ONNX models from real
``.asso`` packages) through :func:`asso.arena.execution.execute_tournament`.
Where strict isolation is not available (non-Linux) the entrant loader is
patched to the runtime's diagnostic isolation, which still executes the
model in a contained child process; the Linux-only tests assert the real
strict/certified contract.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from asso.arena import execution
from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import session_scope
from asso.arena.entrant_service import EntrantService
from asso.arena.errors import IsolationUnavailable, LedgerDivergence
from asso.arena.execution import (
    RosterEntry,
    TournamentOutcome,
    check_anchor,
    edition_storage,
    ensure_holdout_key,
    execute_tournament,
    open_ledger,
)
from asso.arena.models import ExecutionClass, Job, Role, TournamentMode
from asso.bench.runner import Entrant
from tests.runtime_support import demo_package
from tests.test_arena.conftest import LINUX


def _admin() -> Actor:
    return Actor(id="admin-1", label="admin", role=Role.ADMIN, edition_id=None)


async def _aiter(data: bytes) -> AsyncIterator[bytes]:
    yield data


@pytest.fixture
def diagnostic_isolation(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """The effective isolation mode: real strict on Linux, diagnostic elsewhere."""
    if LINUX:
        yield "strict"
        return
    from asso.bench.runner import open_package_entrant as real_open

    def open_diagnostic(data: bytes, name: str, stack: ExitStack, **kwargs: Any) -> Entrant:
        kwargs.pop("isolation", None)
        return real_open(data, name, stack, isolation="diagnostic", **kwargs)

    monkeypatch.setattr(execution, "open_package_entrant", open_diagnostic)
    yield "diagnostic"


async def _complete_validation_jobs(
    session: AsyncSession, config: ArenaConfig, entrant_id: str
) -> None:
    """Bookkeeping: these packages are already validated by the test setup."""
    from asso.arena.models import Job, JobStatus, JobType

    jobs = (
        (
            await session.execute(
                select(Job).where(Job.job_type == JobType.VALIDATION, Job.entity_id == entrant_id)
            )
        )
        .scalars()
        .all()
    )
    for job in jobs:
        job.status = JobStatus.COMPLETED


async def _packages(
    config: ArenaConfig, database_url: str, edition_id: str, count: int, base: int = 100
) -> tuple[list[RosterEntry], dict[str, bytes]]:
    """Register ``count`` distinct active packages; returns (roster, packages)."""
    roster: list[RosterEntry] = []
    packages: dict[str, bytes] = {}
    async with session_scope(database_url) as session:
        service = EntrantService(session, config)
        for index in range(count):
            data = demo_package(base + index)
            entrant, _ = await service.ingest(
                actor=_admin(),
                edition_id=edition_id,
                label=f"model-{base + index}",
                stream=_aiter(data),
            )
            await service.apply_validation_result(
                actor=_admin(), entrant_id=entrant.id, valid=True, manifest={"name": entrant.label}
            )
            await _complete_validation_jobs(session, config, entrant.id)
            roster.append(
                RosterEntry(
                    entrant_id=entrant.id,
                    label=entrant.label,
                    package_sha256=entrant.package_sha256,
                )
            )
            packages[entrant.id] = data
    return roster, packages


class TestValidationMetadata:
    def test_validation_summary_maps_to_flat_registry_metadata(self) -> None:
        """P05 nests the model facts; the registry columns are flat."""
        from asso.arena.execution import normalized_manifest
        from asso.runtime.validate import inspect_package

        summary = inspect_package(demo_package(7))
        assert normalized_manifest(summary) == {
            "name": "demo-7",
            "input_dim": 257,
            "output_rank": 1,
            "opset": 17,
        }

    @pytest.mark.skipif(not LINUX, reason="strict isolation is Linux-only")
    def test_strict_validation_worker_reports_the_metadata(self) -> None:
        outcome = execution.run_validation(demo_package(9))
        assert outcome.valid and outcome.certified
        assert outcome.manifest == {
            "name": "demo-9",
            "input_dim": 257,
            "output_rank": 1,
            "opset": 17,
        }


class TestRealPlays:
    def test_execute_clone_is_verified(
        self, config: ArenaConfig, database_url: str, edition_id: str, diagnostic_isolation: str
    ) -> None:
        import asyncio

        async def _run() -> TournamentOutcome:
            roster, packages = await _packages(config, database_url, edition_id, 2, base=100)
            return await asyncio.to_thread(
                execute_tournament,
                mode=TournamentMode.CLONE,
                distributions=1,
                execution_class=ExecutionClass.DEVELOPMENT,
                roster=roster,
                packages=packages,
                sizing_reference=None,
                anchor=None,
                config=config,
                edition_id=edition_id,
            )

        outcome = asyncio.run(_run())
        report = outcome.report
        assert report["mode"] == "clone"
        assert report["namespace"] == "development"
        # 2 entrants -> 1 pair * 8 seatings per distribution.
        assert len(report["plays"]) == 8
        completed = [play for play in report["plays"] if play["forfeit"] is None]
        assert completed, "the demo models must actually play"
        assert all(play["points"] is not None for play in completed)
        assert outcome.verification["numerical"] == "recomputed"
        assert outcome.verification["plays_replayed"] == len(report["plays"])
        assert outcome.verification["replay_coverage"] == "full"
        assert outcome.new_anchor is None


class TestFailClosed:
    def test_strict_isolation_missing_fails_closed(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        """Without an injected diagnostic loader, non-Linux must refuse."""
        import asyncio

        if LINUX:
            pytest.skip("strict isolation is available on Linux")

        async def _run() -> None:
            roster, packages = await _packages(config, database_url, edition_id, 2, base=200)
            await asyncio.to_thread(
                execute_tournament,
                mode=TournamentMode.CLONE,
                distributions=1,
                execution_class=ExecutionClass.DEVELOPMENT,
                roster=roster,
                packages=packages,
                sizing_reference=None,
                anchor=None,
                config=config,
                edition_id=edition_id,
            )

        with pytest.raises(IsolationUnavailable):
            asyncio.run(_run())


class TestOfficialLedger:
    def test_holdout_key_lives_outside_the_db(self, config: ArenaConfig, edition_id: str) -> None:
        key = ensure_holdout_key(config, edition_id)
        path = edition_storage(config, edition_id) / "holdout.key"
        assert path.exists()
        assert key == path.read_bytes() or len(key) >= 16
        assert ensure_holdout_key(config, edition_id) == key

    def test_anchor_must_match_the_ledger_head(self, config: ArenaConfig, edition_id: str) -> None:
        ledger = open_ledger(config, edition_id)
        check_anchor(ledger, None)
        from asso.bench.ledger import GENESIS

        check_anchor(ledger, (GENESIS, 0))
        with pytest.raises(LedgerDivergence):
            check_anchor(ledger, ("f" * 64, 3))

    def test_official_holdout_runs_once_and_consumes(
        self, config: ArenaConfig, database_url: str, edition_id: str, diagnostic_isolation: str
    ) -> None:
        import asyncio

        async def _first() -> TournamentOutcome:
            roster, packages = await _packages(config, database_url, edition_id, 2, base=300)
            return await asyncio.to_thread(
                execute_tournament,
                mode=TournamentMode.CLONE,
                distributions=1,
                execution_class=ExecutionClass.OFFICIAL,
                roster=roster,
                packages=packages,
                sizing_reference="a" * 64,
                anchor=None,
                config=config,
                edition_id=edition_id,
            )

        outcome = asyncio.run(_first())
        assert outcome.report["namespace"] == "holdout"
        assert outcome.report["registration"]["plan_digest"]
        assert outcome.new_anchor is not None
        head, seq = outcome.new_anchor
        assert len(head) == 64 and seq >= 2

        # The same models cannot be evaluated on this holdout a second time.
        async def _second() -> TournamentOutcome:
            roster, packages = await _packages(config, database_url, edition_id, 2, base=300)
            return await asyncio.to_thread(
                execute_tournament,
                mode=TournamentMode.CLONE,
                distributions=1,
                execution_class=ExecutionClass.OFFICIAL,
                roster=roster,
                packages=packages,
                sizing_reference="a" * 64,
                anchor=(head, seq),
                config=config,
                edition_id=edition_id,
            )

        with pytest.raises(Exception) as excinfo:
            asyncio.run(_second())
        assert "holdout" in str(excinfo.value).lower() or "consumed" in str(excinfo.value).lower()

    def test_removed_ledger_file_is_detected(
        self, config: ArenaConfig, database_url: str, edition_id: str, diagnostic_isolation: str
    ) -> None:
        """The DB anchor survives file loss: a new run is refused."""
        import asyncio

        async def _run(anchor: tuple[str, int] | None) -> TournamentOutcome:
            roster, packages = await _packages(config, database_url, edition_id, 2, base=400)
            return await asyncio.to_thread(
                execute_tournament,
                mode=TournamentMode.CLONE,
                distributions=1,
                execution_class=ExecutionClass.OFFICIAL,
                roster=roster,
                packages=packages,
                sizing_reference="b" * 64,
                anchor=anchor,
                config=config,
                edition_id=edition_id,
            )

        outcome = asyncio.run(_run(None))
        assert outcome.new_anchor is not None
        ledger_path = edition_storage(config, edition_id) / "holdout-ledger.jsonl"
        ledger_path.unlink()
        with pytest.raises(LedgerDivergence):
            asyncio.run(_run(outcome.new_anchor))


def _populate_ledger(config: ArenaConfig, edition_id: str) -> None:
    from asso.arena.execution import ensure_holdout_key, open_ledger
    from asso.bench.ledger import BenchPlan
    from asso.bench.protocol import OFFICIAL_PROTOCOL_DIGEST
    from asso.bench.seeds import holdout_commitment

    key = ensure_holdout_key(config, edition_id)
    ledger = open_ledger(config, edition_id)
    plan = BenchPlan(
        protocol_digest=OFFICIAL_PROTOCOL_DIGEST,
        mode="clone",
        distributions=1,
        holdout_commitment=holdout_commitment(key),
        entrants=(("a", "1" * 64), ("b", "2" * 64)),
        sizing_reference="a" * 64,
    )
    ledger.freeze_plan(plan)


class TestLedgerAnchorReconciliation:
    """A ledger that advanced without a committed DB anchor is a divergence."""

    def _populate(self, config: ArenaConfig, edition_id: str) -> None:
        _populate_ledger(config, edition_id)

    def test_populated_ledger_with_a_missing_anchor_is_refused(
        self, config: ArenaConfig, edition_id: str
    ) -> None:
        """The crash window: ledger written, DB anchor never committed."""
        self._populate(config, edition_id)
        from asso.arena.execution import open_ledger

        with pytest.raises(LedgerDivergence) as excinfo:
            check_anchor(open_ledger(config, edition_id), None)
        assert "without a committed DB anchor" in str(excinfo.value)

    def test_populated_ledger_with_a_genesis_anchor_is_refused(
        self, config: ArenaConfig, edition_id: str
    ) -> None:
        self._populate(config, edition_id)
        from asso.arena.execution import open_ledger
        from asso.bench.ledger import GENESIS

        with pytest.raises(LedgerDivergence):
            check_anchor(open_ledger(config, edition_id), (GENESIS, 0))

    def test_empty_ledger_with_a_later_anchor_is_refused(
        self, config: ArenaConfig, edition_id: str
    ) -> None:
        from asso.arena.execution import open_ledger

        with pytest.raises(LedgerDivergence) as excinfo:
            check_anchor(open_ledger(config, edition_id), ("a" * 64, 3))
        assert "empty" in str(excinfo.value)

    def test_fresh_edition_may_start(self, config: ArenaConfig, edition_id: str) -> None:
        from asso.arena.execution import open_ledger

        check_anchor(open_ledger(config, edition_id), None)

    def test_official_run_after_an_uncommitted_anchor_fails_closed(
        self,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        diagnostic_isolation: str,
    ) -> None:
        """Simulates the crash: the ledger advanced, the anchor row is absent."""
        import asyncio

        self._populate(config, edition_id)
        with pytest.raises(LedgerDivergence):
            asyncio.run(_execute_official(config, database_url, edition_id, base=1300, anchor=None))


async def _execute_official(
    config: ArenaConfig,
    database_url: str,
    edition_id: str,
    *,
    base: int,
    anchor: tuple[str, int] | None,
) -> TournamentOutcome:
    import asyncio

    roster, packages = await _packages(config, database_url, edition_id, 2, base=base)
    return await asyncio.to_thread(
        execute_tournament,
        mode=TournamentMode.CLONE,
        distributions=1,
        execution_class=ExecutionClass.OFFICIAL,
        roster=roster,
        packages=packages,
        sizing_reference="b" * 64,
        anchor=anchor,
        config=config,
        edition_id=edition_id,
    )


async def _verified_pilot_digest(
    config: ArenaConfig,
    database_url: str,
    edition_id: str,
    roster: list[RosterEntry],
    packages: dict[str, bytes],
    *,
    name: str,
) -> str:
    """Run a development tournament and persist its verified report.

    Returns its ``results_digest``, i.e. the sizing evidence an official
    tournament of the same edition and roster must quote.
    """
    import asyncio

    from asso.arena.job_service import JobService
    from asso.arena.models import ExecutionClass, JobStatus, JobType, TournamentMode
    from asso.arena.tournament_service import TournamentService

    async with session_scope(database_url) as session:
        service = TournamentService(session, config)
        pilot = await service.create(
            actor=_admin(),
            edition_id=edition_id,
            name=name,
            mode=TournamentMode.CLONE,
            distributions=1,
        )
        for entry in roster:
            await service.add_entrant(
                actor=_admin(), tournament_id=pilot.id, entrant_id=entry.entrant_id
            )
        pilot_id = pilot.id
    outcome = await asyncio.to_thread(
        execute_tournament,
        mode=TournamentMode.CLONE,
        distributions=1,
        execution_class=ExecutionClass.DEVELOPMENT,
        roster=roster,
        packages=packages,
        sizing_reference=None,
        anchor=None,
        config=config,
        edition_id=edition_id,
    )
    async with session_scope(database_url) as session:
        service = TournamentService(session, config)
        row = await service.get_tournament(pilot_id)
        row.status = __import__(
            "asso.arena.models", fromlist=["TournamentStatus"]
        ).TournamentStatus.RUNNING
        await session.flush()
        job = await JobService(session, config).enqueue(
            actor=_admin(),
            job_type=JobType.TOURNAMENT,
            entity_id=pilot_id,
            snapshot_digest="f" * 64,
            edition_id=edition_id,
            tournament_id=pilot_id,
        )
        await service.complete(
            actor=_admin(),
            tournament=row,
            job=job,
            report_payload=outcome.report,
            verification=outcome.verification,
        )
        # The pilot is already executed here: keep its bookkeeping job out of
        # the queue so the runner only sees the tournament under test.
        job.status = JobStatus.COMPLETED
        await session.flush()
    return str(outcome.report["results_digest"])


class TestEditionSerialization:
    """ADR-0013: official operations on one edition are serialized."""

    def test_edition_is_born_with_a_genesis_anchor(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        import asyncio

        from asso.arena.editions import anchor_of
        from asso.arena.execution import open_ledger
        from asso.bench.ledger import GENESIS

        async def _read() -> tuple[str, int]:
            async with session_scope(database_url) as session:
                return await anchor_of(session, edition_id)

        assert asyncio.run(_read()) == (GENESIS, 0)
        # A fresh edition: empty ledger, genesis anchor -> allowed.
        check_anchor(open_ledger(config, edition_id), asyncio.run(_read()))

    def test_second_official_operation_on_the_same_edition_is_refused(
        self, config: ArenaConfig, edition_id: str
    ) -> None:
        import asyncio

        from asso.arena.editions import edition_operation_lock
        from asso.arena.errors import EditionBusy

        async def _contend() -> None:
            async with edition_operation_lock(config.database_url, edition_id):
                # A second, concurrent official operation must not start.
                with pytest.raises(EditionBusy):
                    async with edition_operation_lock(config.database_url, edition_id):
                        pass

        asyncio.run(_contend())

    def test_lock_is_released_after_the_operation(
        self, config: ArenaConfig, edition_id: str
    ) -> None:
        import asyncio

        from asso.arena.editions import edition_operation_lock

        async def _twice() -> None:
            async with edition_operation_lock(config.database_url, edition_id):
                pass
            async with edition_operation_lock(config.database_url, edition_id):
                pass

        asyncio.run(_twice())

    def test_official_runner_persists_the_anchor_and_continues_from_it(
        self,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        diagnostic_isolation: str,
    ) -> None:
        """The real runner writes the anchor; the next run resumes from it."""
        import asyncio

        from asso.arena.editions import anchor_of
        from asso.arena.models import ExecutionClass, JobStatus, TournamentMode
        from asso.arena.runner import ArenaRunner
        from asso.arena.tournament_service import TournamentService

        async def _prepare(base: int) -> tuple[str, str]:
            roster, packages = await _packages(config, database_url, edition_id, 2, base=base)
            reference = await _verified_pilot_digest(
                config, database_url, edition_id, roster, packages, name=f"pilot-{base}"
            )
            async with session_scope(database_url) as session:
                service = TournamentService(session, config)
                tournament = await service.create(
                    actor=_admin(),
                    edition_id=edition_id,
                    name=f"official-run-{base}",
                    mode=TournamentMode.CLONE,
                    distributions=1,
                    execution_class=ExecutionClass.OFFICIAL,
                    sizing_reference=reference,
                )
                for entry in roster:
                    await service.add_entrant(
                        actor=_admin(),
                        tournament_id=tournament.id,
                        entrant_id=entry.entrant_id,
                    )
                _tournament, job = await service.start(actor=_admin(), tournament_id=tournament.id)
                return tournament.id, job.id

        first_id, first_job = asyncio.run(_prepare(1500))
        runner = ArenaRunner(config)
        claim = asyncio.run(runner._claim_any())
        assert claim is not None and claim.job_id == first_job
        asyncio.run(runner._run_claim(claim))

        async def _state(tournament_id: str, job_id: str) -> tuple[str, str, bool, tuple[str, int]]:
            async with session_scope(database_url) as session:
                service = TournamentService(session, config)
                report = await service.get_report(tournament_id)
                job = await session.get(Job, job_id)
                anchor = await anchor_of(session, edition_id)
                assert job is not None
                return (
                    job.status.value,
                    "report" if report is not None else "none",
                    bool(report.certified) if report is not None else False,
                    anchor,
                )

        status, report_state, certified, anchor = asyncio.run(_state(first_id, first_job))
        assert status == JobStatus.COMPLETED.value
        assert report_state == "report"
        assert anchor[1] >= 2  # freeze + claim + run recorded
        # Isolation contract: a strict Linux run is certified (registration
        # verified against the ledger, full replay); the diagnostic fallback
        # is verified but never certified (review recheck of 5218536).
        assert certified is (diagnostic_isolation == "strict")

        # A second official run resumes from the persisted anchor.
        second_id, second_job = asyncio.run(_prepare(1510))
        claim = asyncio.run(runner._claim_any())
        assert claim is not None and claim.job_id == second_job
        asyncio.run(runner._run_claim(claim))
        status, report_state, second_certified, second_anchor = asyncio.run(
            _state(second_id, second_job)
        )
        assert status == JobStatus.COMPLETED.value
        assert report_state == "report"
        assert second_certified is (diagnostic_isolation == "strict")
        assert second_anchor[1] > anchor[1]

    def test_runner_interrupts_when_the_ledger_and_anchor_diverge(
        self,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        diagnostic_isolation: str,
    ) -> None:
        """Crash recovery through the real runner: never re-run a consumed claim."""
        import asyncio

        from asso.arena.models import ExecutionClass, JobStatus, TournamentMode
        from asso.arena.runner import ArenaRunner
        from asso.arena.tournament_service import TournamentService

        _populate_ledger(config, edition_id)  # ledger advanced, anchor still genesis

        async def _prepare() -> tuple[str, str]:
            roster, packages = await _packages(config, database_url, edition_id, 2, base=1600)
            reference = await _verified_pilot_digest(
                config, database_url, edition_id, roster, packages, name="pilot-diverged"
            )
            async with session_scope(database_url) as session:
                service = TournamentService(session, config)
                tournament = await service.create(
                    actor=_admin(),
                    edition_id=edition_id,
                    name="diverged",
                    mode=TournamentMode.CLONE,
                    distributions=1,
                    execution_class=ExecutionClass.OFFICIAL,
                    sizing_reference=reference,
                )
                for entry in roster:
                    await service.add_entrant(
                        actor=_admin(),
                        tournament_id=tournament.id,
                        entrant_id=entry.entrant_id,
                    )
                _tournament, job = await service.start(actor=_admin(), tournament_id=tournament.id)
                return tournament.id, job.id

        tournament_id, job_id = asyncio.run(_prepare())
        runner = ArenaRunner(config)
        claim = asyncio.run(runner._claim_any())
        assert claim is not None and claim.job_id == job_id
        asyncio.run(runner._run_claim(claim))

        async def _state() -> tuple[str, str]:
            async with session_scope(database_url) as session:
                service = TournamentService(session, config)
                tournament = await service.get_tournament(tournament_id)
                job = await session.get(Job, job_id)
                assert job is not None
                return job.status.value, tournament.status.value

        status, tournament_status = asyncio.run(_state())
        assert status == JobStatus.INTERRUPTED.value
        assert tournament_status == "failed"
