"""CP11 demo: eight distinct demo models, clone, mixed and the official holdout.

Runs the checkpoint the review asked for (P11 step §5): eight distinct
``.asso`` packages (eight archive hashes), a clone tournament over all pairs
and a balanced mixed tournament. For eight entrants a complete mixed cycle
requires 210 distributions (``C(8,4) * 3`` tables), i.e. 1680 plays;
:mod:`asso.bench.schedule` refuses any other size.

Certification is a P10 concept reserved to the **official holdout**
(``_certification_claim`` requires the holdout namespace, a ledger
registration and certified entrants). The development tournaments are
therefore verified — recomputed results, full replay, no forfeits — but
explicitly **not** certified; only the official holdout run can be certified,
and that is what this demo asserts.

This test needs Linux strict isolation and is excluded from the default run
(``arena_demo`` marker). It writes the artifact JSON next to the run::

    pytest -m arena_demo tests/test_arena/test_arena_cp11_demo.py
"""

from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import session_scope
from asso.arena.entrant_service import EntrantService
from asso.arena.execution import RosterEntry, execute_tournament
from asso.arena.models import ExecutionClass, Role, TournamentMode
from tests.runtime_support import demo_package

pytestmark = [pytest.mark.arena_demo, pytest.mark.asyncio]

ENTRANTS = 8
MIXED_DISTRIBUTIONS = 210  # C(8,4) * 3 balanced tables


def _admin() -> Actor:
    return Actor(id="demo-admin", label="demo", role=Role.ADMIN, edition_id=None)


async def _aiter(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def _roster(
    config: ArenaConfig, database_url: str, edition_id: str, base: int = 1000
) -> tuple[list[RosterEntry], dict[str, bytes]]:
    roster: list[RosterEntry] = []
    packages: dict[str, bytes] = {}
    async with session_scope(database_url) as session:
        entrants = EntrantService(session, config)
        for index in range(ENTRANTS):
            data = demo_package(base + index)
            entrant, _ = await entrants.ingest(
                actor=_admin(),
                edition_id=edition_id,
                label=f"demo-{base + index}",
                stream=_aiter(data),
            )
            await entrants.apply_validation_result(
                actor=_admin(),
                entrant_id=entrant.id,
                valid=True,
                manifest={"name": entrant.label},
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


@pytest.fixture(scope="module")
def artifact_dir() -> Path:
    directory = Path("var") / "cp11"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _check_development(
    report: dict[str, Any], expected_plays: int, verification: dict[str, Any]
) -> None:
    """Development tournaments: real plays, recomputed results, full replay."""
    assert len(report["plays"]) == expected_plays
    forfeits = [play for play in report["plays"] if play["forfeit"] is not None]
    assert not forfeits, f"{len(forfeits)} technical forfeits block certification"
    assert len({entrant["sha256"] for entrant in report["entrants"]}) == ENTRANTS
    assert report["namespace"] == "development"
    assert report["registration"] is None
    assert verification["numerical"] == "recomputed"
    assert verification["forfeits_not_replayed"] == 0
    assert verification["replay_coverage"] == "full"
    # P10: certification belongs to the official holdout only.
    assert report["certification"]["claimed"] is False
    assert verification["certified"] is False


async def test_cp11_eight_model_clone(
    config: ArenaConfig, database_url: str, edition_id: str, artifact_dir: Path
) -> None:
    import asyncio

    roster, packages = await _roster(config, database_url, edition_id)
    assert len({entry.package_sha256 for entry in roster}) == ENTRANTS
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
    report = outcome.report
    # 28 pairs * 4 rotations * 2 team swaps = 224 plays.
    _check_development(report, ENTRANTS * (ENTRANTS - 1) // 2 * 8, outcome.verification)
    artifact = {
        "mode": "clone",
        "execution_class": "development",
        "entrants": ENTRANTS,
        "distributions": 1,
        "plays": len(report["plays"]),
        "results_digest": report["results_digest"],
        "verified": outcome.verification["ok"],
        "certified": outcome.certified,
        "leaderboard": report["results"]["leaderboard"],
        "verification": outcome.verification,
        "elapsed_s": report["operational"]["elapsed_s"],
    }
    (artifact_dir / "clone.json").write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    print(json.dumps(artifact, indent=2)[:2000])


async def test_cp11_eight_model_mixed(
    config: ArenaConfig, database_url: str, edition_id: str, artifact_dir: Path
) -> None:
    import asyncio

    roster, packages = await _roster(config, database_url, edition_id)
    outcome = await asyncio.to_thread(
        execute_tournament,
        mode=TournamentMode.MIXED,
        distributions=MIXED_DISTRIBUTIONS,
        execution_class=ExecutionClass.DEVELOPMENT,
        roster=roster,
        packages=packages,
        sizing_reference=None,
        anchor=None,
        config=config,
        edition_id=edition_id,
    )
    report = outcome.report
    _check_development(report, MIXED_DISTRIBUTIONS * 8, outcome.verification)
    assert report["results"]["blocks"] == MIXED_DISTRIBUTIONS
    assert len(report["results"]["entrants"]) == ENTRANTS
    artifact = {
        "mode": "mixed",
        "execution_class": "development",
        "entrants": ENTRANTS,
        "distributions": MIXED_DISTRIBUTIONS,
        "plays": len(report["plays"]),
        "results_digest": report["results_digest"],
        "verified": outcome.verification["ok"],
        "certified": outcome.certified,
        "leaderboard": report["results"]["leaderboard"],
        "verification": outcome.verification,
        "elapsed_s": report["operational"]["elapsed_s"],
        "python": sys.version,
    }
    (artifact_dir / "mixed.json").write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    print(json.dumps(artifact, indent=2)[:2000])


async def test_cp11_official_holdout_is_certified(
    config: ArenaConfig, database_url: str, edition_id: str, artifact_dir: Path
) -> None:
    """Only the official holdout can be certified (P10 contract)."""
    import asyncio

    roster, packages = await _roster(config, database_url, edition_id, base=1100)
    outcome = await asyncio.to_thread(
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
    report = outcome.report
    assert report["namespace"] == "holdout"
    assert report["registration"] is not None
    assert outcome.verification["registration"] == "verified against the holdout ledger"
    assert outcome.verification["replay_coverage"] == "full"
    assert outcome.verification["forfeits_not_replayed"] == 0
    assert outcome.verification["certification_claim"] is True
    assert outcome.certified is True
    assert outcome.new_anchor is not None
    head, seq = outcome.new_anchor
    artifact = {
        "mode": "clone",
        "execution_class": "official",
        "entrants": ENTRANTS,
        "distributions": 1,
        "plays": len(report["plays"]),
        "results_digest": report["results_digest"],
        "plan_digest": report["registration"]["plan_digest"],
        "ledger_anchor": {"head": head, "seq": seq},
        "certified": outcome.certified,
        "verification": outcome.verification,
        "leaderboard": report["results"]["leaderboard"],
        "elapsed_s": report["operational"]["elapsed_s"],
    }
    (artifact_dir / "official.json").write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    print(json.dumps(artifact, indent=2)[:2000])
