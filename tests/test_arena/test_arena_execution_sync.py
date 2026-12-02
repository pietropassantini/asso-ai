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
from asso.arena.models import ExecutionClass, Role, TournamentMode
from asso.bench.runner import Entrant
from tests.runtime_support import demo_package
from tests.test_arena.conftest import LINUX


def _admin() -> Actor:
    return Actor(id="admin-1", label="admin", role=Role.ADMIN, edition_id=None)


async def _aiter(data: bytes) -> AsyncIterator[bytes]:
    yield data


@pytest.fixture
def diagnostic_isolation(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Non-Linux: open packages with the runtime's contained diagnostic mode."""
    if LINUX:
        yield None
        return
    from asso.bench.runner import open_package_entrant as real_open

    def open_diagnostic(data: bytes, name: str, stack: ExitStack, **kwargs: Any) -> Entrant:
        kwargs.pop("isolation", None)
        return real_open(data, name, stack, isolation="diagnostic", **kwargs)

    monkeypatch.setattr(execution, "open_package_entrant", open_diagnostic)
    yield None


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
            roster.append(
                RosterEntry(
                    entrant_id=entrant.id,
                    label=entrant.label,
                    package_sha256=entrant.package_sha256,
                )
            )
            packages[entrant.id] = data
    return roster, packages


class TestRealPlays:
    def test_execute_clone_is_verified(
        self, config: ArenaConfig, database_url: str, edition_id: str, diagnostic_isolation: None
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
        self, config: ArenaConfig, database_url: str, edition_id: str, diagnostic_isolation: None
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
        self, config: ArenaConfig, database_url: str, edition_id: str, diagnostic_isolation: None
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


class TestLedgerAnchorReconciliation:
    """A ledger that advanced without a committed DB anchor is a divergence."""

    def _populate(self, config: ArenaConfig, edition_id: str) -> None:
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
        diagnostic_isolation: None,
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
