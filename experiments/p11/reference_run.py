"""CP11 demo artifact generator: eight distinct demo models.

Runs the arena vertical slice on eight reproducible ``.asso`` packages and
writes the artifacts the checkpoint asks for (hashes, counts, durations,
verified reports)::

    python -m experiments.cp11.reference_run --database-url sqlite+aiosqlite:///var/cp11.db

``--isolation diagnostic`` exists for developer machines where the runtime
cannot enforce strict isolation (Windows); those artifacts are marked
``"certified": false`` and are **not** CP11 evidence. The Linux reference run
uses ``strict`` (the default for arena execution) and yields certified
reports.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from asso.arena import execution
from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import create_all, session_scope
from asso.arena.entrant_service import EntrantService
from asso.arena.execution import RosterEntry, execute_tournament
from asso.arena.models import Edition, EditionStatus, ExecutionClass, Role, TournamentMode
from asso.bench.runner import Entrant
from asso.bench.runner import open_package_entrant as strict_open

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.runtime_support import demo_package

ENTRANTS = 8
MIXED_DISTRIBUTIONS = 210  # C(8,4) <= 70 tables * 3 splits

ADMIN = Actor(id="cp11-demo", label="cp11-demo", role=Role.ADMIN, edition_id=None)


def install_diagnostic_isolation() -> None:
    """Developer fallback: contained diagnostic workers instead of strict."""

    def open_diagnostic(data: bytes, name: str, stack: ExitStack, **kwargs: Any) -> Entrant:
        kwargs.pop("isolation", None)
        return strict_open(data, name, stack, isolation="diagnostic", **kwargs)

    execution.open_package_entrant = open_diagnostic  # type: ignore[assignment]


async def _stream(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def _seed(config: ArenaConfig) -> tuple[str, list[RosterEntry], dict[str, bytes]]:
    edition_id = str(uuid.uuid4())
    async with session_scope(config.database_url) as session:
        session.add(
            Edition(id=edition_id, name=f"cp11-{edition_id[:8]}", status=EditionStatus.ACTIVE)
        )
        await session.flush()
        entrants = EntrantService(session, config)
        roster: list[RosterEntry] = []
        packages: dict[str, bytes] = {}
        for index in range(ENTRANTS):
            data = demo_package(1000 + index)
            entrant, _ = await entrants.ingest(
                actor=ADMIN,
                edition_id=edition_id,
                label=f"demo-{index}",
                stream=_stream(data),
            )
            await entrants.apply_validation_result(
                actor=ADMIN,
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
    return edition_id, roster, packages


def _run_mode(
    mode: TournamentMode,
    distributions: int,
    roster: list[RosterEntry],
    packages: dict[str, bytes],
    config: ArenaConfig,
    edition_id: str,
    progress: Callable[[int, int], None] | None = None,
    *,
    execution_class: ExecutionClass = ExecutionClass.DEVELOPMENT,
    anchor: tuple[str, int] | None = None,
) -> dict[str, Any]:
    started = time.monotonic()
    outcome = execute_tournament(
        mode=mode,
        distributions=distributions,
        execution_class=execution_class,
        roster=roster,
        packages=packages,
        sizing_reference="a" * 64 if execution_class == ExecutionClass.OFFICIAL else None,
        anchor=anchor,
        config=config,
        edition_id=edition_id,
        progress=progress,
    )
    report = outcome.report
    forfeits = [play for play in report["plays"] if play["forfeit"] is not None]
    result: dict[str, Any] = {
        "mode": mode.value,
        "execution_class": execution_class.value,
        "namespace": report["namespace"],
        "entrants": ENTRANTS,
        "distinct_package_hashes": sorted({entry.package_sha256 for entry in roster}),
        "distributions": distributions,
        "plays": len(report["plays"]),
        "forfeits": len(forfeits),
        "elapsed_s": round(time.monotonic() - started, 3),
        "bench_elapsed_s": report["operational"]["elapsed_s"],
        "results_digest": report["results_digest"],
        "certified": outcome.certified,
        "verification": outcome.verification,
        "leaderboard": report["results"]["leaderboard"],
        "blocks": report["results"]["blocks"],
        "anchor": None if outcome.new_anchor is None else list(outcome.new_anchor),
    }
    if report["registration"] is not None:
        result["plan_digest"] = report["registration"]["plan_digest"]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CP11 eight-model demo")
    parser.add_argument("--database-url", default="sqlite+aiosqlite:///var/cp11/arena.db")
    parser.add_argument("--storage-dir", default="var/cp11/storage")
    parser.add_argument("--out", default="experiments/p11")
    parser.add_argument("--isolation", choices=["strict", "diagnostic"], default="strict")
    parser.add_argument("--mixed-distributions", type=int, default=MIXED_DISTRIBUTIONS)
    parser.add_argument("--skip-mixed", action="store_true")
    args = parser.parse_args(argv)

    if args.isolation == "diagnostic":
        install_diagnostic_isolation()
        print("WARNING: diagnostic isolation -> reports are NOT certified", file=sys.stderr)

    storage = Path(args.storage_dir)
    storage.mkdir(parents=True, exist_ok=True)
    Path(args.database_url.split("///")[-1]).parent.mkdir(parents=True, exist_ok=True)
    config = ArenaConfig(database_url=args.database_url, storage_dir=storage)

    async def _setup() -> tuple[str, list[RosterEntry], dict[str, bytes]]:
        await create_all(config.database_url)
        return await _seed(config)

    edition_id, roster, packages = asyncio.run(_setup())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, Any] = {
        "python": sys.version,
        "isolation": args.isolation,
        "platform": sys.platform,
        "entrants": ENTRANTS,
    }

    def progress(done: int, total: int) -> None:
        if done == total or done % 25 == 0:
            print(f"  {done}/{total} distributions", file=sys.stderr)

    artifacts["clone"] = _run_mode(
        TournamentMode.CLONE, 1, roster, packages, config, edition_id, progress
    )
    (out / "cp11-clone.json").write_text(json.dumps(artifacts["clone"], indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in artifacts["clone"].items() if k != "leaderboard"}, indent=2))

    if not args.skip_mixed:
        artifacts["mixed"] = _run_mode(
            TournamentMode.MIXED,
            args.mixed_distributions,
            roster,
            packages,
            config,
            edition_id,
            progress,
        )
        (out / "cp11-mixed.json").write_text(
            json.dumps(artifacts["mixed"], indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {k: v for k, v in artifacts["mixed"].items() if k != "leaderboard"}, indent=2
            )
        )

    # Certification is a P10 concept reserved to the official holdout: the
    # development runs above are verified but never certified.
    artifacts["official"] = _run_mode(
        TournamentMode.CLONE,
        1,
        roster,
        packages,
        config,
        edition_id,
        progress,
        execution_class=ExecutionClass.OFFICIAL,
    )
    (out / "cp11-official.json").write_text(
        json.dumps(artifacts["official"], indent=2), encoding="utf-8"
    )
    print(
        json.dumps({k: v for k, v in artifacts["official"].items() if k != "leaderboard"}, indent=2)
    )

    artifacts["env"] = {
        key: os.environ.get(key)
        for key in ("CI", "GITHUB_ACTIONS", "RUNNER_OS")
        if os.environ.get(key)
    }
    (out / "cp11-summary.json").write_text(json.dumps(artifacts, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
