"""CP11 demo artifact generator: eight distinct demo models, queued pipeline.

Runs the checkpoint vertical slice — upload → strict validation jobs →
frozen snapshot → tournament job → runner → report persisted — for eight
reproducible ``.asso`` packages and writes the artifacts the checkpoint asks
for (hashes, counts, durations, verified reports)::

    python -m experiments.p11.reference_run --database-url sqlite+aiosqlite:///var/cp11/arena.db

``--isolation diagnostic`` exists for developer machines where the runtime
cannot enforce strict isolation (Windows); those artifacts are marked
``"certified": false`` and are **not** CP11 evidence. The Linux reference run
uses ``strict`` and yields certified official reports.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections.abc import AsyncIterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from sqlalchemy import select

from asso.arena import execution
from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import create_all, session_scope
from asso.arena.editions import create_edition
from asso.arena.entrant_service import EntrantService
from asso.arena.models import (
    ExecutionClass,
    Job,
    JobStatus,
    JobType,
    Role,
    TournamentMode,
)
from asso.arena.runner import ArenaRunner
from asso.arena.tournament_service import TournamentService
from asso.bench.runner import Entrant
from asso.bench.runner import open_package_entrant as strict_open

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.runtime_support import demo_package

ENTRANTS = 8
MIXED_DISTRIBUTIONS = 210  # C(8,4) <= 70 tables * 3 splits

ADMIN = Actor(id="cp11-demo", label="cp11-demo", role=Role.ADMIN, edition_id=None)


def install_diagnostic_isolation() -> None:
    """Developer fallback: contained diagnostic workers instead of strict.

    Two entry points have to be redirected: the tournament entrant loader and
    the validation smoke test. Both keep executing the model in a contained
    child process; neither can certify, and the artifacts say so.
    """
    from asso.arena import runner as runner_module
    from asso.arena.execution import ValidationOutcome
    from asso.runtime.limits import DEFAULT_LIMITS
    from asso.runtime.validate import validate_package

    def open_diagnostic(data: bytes, name: str, stack: ExitStack, **kwargs: Any) -> Entrant:
        kwargs.pop("isolation", None)
        return strict_open(data, name, stack, isolation="diagnostic", **kwargs)

    def validate_diagnostic(package_bytes: bytes) -> ValidationOutcome:
        report = validate_package(package_bytes, strict=False, limits=DEFAULT_LIMITS)
        manifest: dict[str, Any] | None = None
        if report.package is not None:
            raw = report.package.get("manifest")
            if isinstance(raw, dict):
                manifest = dict(raw)
        return ValidationOutcome(
            valid=report.valid,
            certified=False,
            manifest=manifest,
            reason=None if report.valid else "; ".join(report.errors),
            isolation_unavailable=any("IsolationUnavailable" in e for e in report.errors),
        )

    execution.open_package_entrant = open_diagnostic  # type: ignore[assignment]
    execution.run_validation = validate_diagnostic  # type: ignore[assignment]
    runner_module.run_validation = validate_diagnostic  # type: ignore[assignment]


async def _stream(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def _seed(config: ArenaConfig, base: int) -> tuple[str, list[str]]:
    async with session_scope(config.database_url) as session:
        edition = await create_edition(session, f"cp11-{base}")
        entrants = EntrantService(session, config)
        ids: list[str] = []
        for index in range(ENTRANTS):
            entrant, _created = await entrants.ingest(
                actor=ADMIN,
                edition_id=edition.id,
                label=f"demo-{base + index}",
                stream=_stream(demo_package(base + index)),
            )
            ids.append(entrant.id)
    return edition.id, ids


async def _drain(runner: ArenaRunner, limit: int = 32) -> list[str]:
    processed: list[str] = []
    for _ in range(limit):
        job_id = await runner.process_next()
        if job_id is None:
            break
        processed.append(job_id)
    return processed


async def _start(
    config: ArenaConfig,
    edition_id: str,
    entrant_ids: list[str],
    *,
    name: str,
    mode: TournamentMode,
    distributions: int,
    execution_class: ExecutionClass,
    sizing_reference: str | None,
) -> tuple[str, str]:
    async with session_scope(config.database_url) as session:
        service = TournamentService(session, config)
        tournament = await service.create(
            actor=ADMIN,
            edition_id=edition_id,
            name=name,
            mode=mode,
            distributions=distributions,
            execution_class=execution_class,
            sizing_reference=sizing_reference,
        )
        for entrant_id in entrant_ids:
            await service.add_entrant(
                actor=ADMIN, tournament_id=tournament.id, entrant_id=entrant_id
            )
        started, job = await service.start(actor=ADMIN, tournament_id=tournament.id)
        return started.id, job.id


async def _report(
    config: ArenaConfig, tournament_id: str, job_id: str
) -> tuple[dict, dict, str, str]:
    async with session_scope(config.database_url) as session:
        service = TournamentService(session, config)
        report = await service.get_report(tournament_id)
        job = await session.get(Job, job_id)
        tournament = await service.get_tournament(tournament_id)
        assert job is not None
        return (
            {} if report is None else dict(report.payload),
            {} if report is None else dict(report.verification),
            job.status.value,
            tournament.status.value,
        )


async def _run_mode(
    config: ArenaConfig,
    runner: ArenaRunner,
    edition_id: str,
    entrant_ids: list[str],
    *,
    name: str,
    mode: TournamentMode,
    distributions: int,
    execution_class: ExecutionClass = ExecutionClass.DEVELOPMENT,
    sizing_reference: str | None = None,
) -> dict[str, Any]:
    started_at = time.monotonic()
    tournament_id, job_id = await _start(
        config,
        edition_id,
        entrant_ids,
        name=name,
        mode=mode,
        distributions=distributions,
        execution_class=execution_class,
        sizing_reference=sizing_reference,
    )
    processed = await _drain(runner)
    assert job_id in processed, processed
    payload, verification, job_status, tournament_status = await _report(
        config, tournament_id, job_id
    )
    assert payload, "the runner must persist the P10 report"
    forfeits = (payload.get("operational") or {}).get("forfeit_audit", [])
    result: dict[str, Any] = {
        "tournament_id": tournament_id,
        "job_id": job_id,
        "mode": payload["mode"],
        "execution_class": execution_class.value,
        "namespace": payload["namespace"],
        "entrants": len(payload["entrants"]),
        "distinct_package_hashes": sorted({e["sha256"] for e in payload["entrants"]}),
        "distributions": payload["distributions"],
        "plays": len(payload["plays"]),
        "forfeits": len(forfeits),
        "job_status": job_status,
        "tournament_status": tournament_status,
        "elapsed_s": round(time.monotonic() - started_at, 3),
        "bench_elapsed_s": (payload.get("operational") or {}).get("elapsed_s"),
        "results_digest": payload["results_digest"],
        "verified": verification.get("ok"),
        "certified": verification.get("certified"),
        "verification": verification,
        "leaderboard": payload["results"]["leaderboard"],
        "blocks": payload["results"]["blocks"],
    }
    if payload.get("registration") is not None:
        result["plan_digest"] = payload["registration"]["plan_digest"]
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
    asyncio.run(create_all(config.database_url))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, Any] = {
        "python": sys.version,
        "isolation": args.isolation,
        "platform": sys.platform,
        "entrants": ENTRANTS,
    }

    async def _main() -> None:
        runner = ArenaRunner(config)
        edition_id, entrant_ids = await _seed(config, 1000)
        # Persisted strict validation jobs, executed by the runner.
        await _drain(runner)
        async with session_scope(config.database_url) as session:
            service = EntrantService(session, config)
            entrants = [await service.get_entrant(entrant_id) for entrant_id in entrant_ids]
            jobs = (
                (await session.execute(select(Job).where(Job.job_type == JobType.VALIDATION)))
                .scalars()
                .all()
            )
        artifacts["validation"] = {
            "jobs": len(jobs),
            "completed": sum(1 for job in jobs if job.status == JobStatus.COMPLETED),
            "entrants_active": sum(1 for e in entrants if e.status.value == "active"),
            "distinct_hashes": len({e.package_sha256 for e in entrants}),
        }
        print(json.dumps(artifacts["validation"], indent=2))

        artifacts["clone"] = await _run_mode(
            config,
            runner,
            edition_id,
            entrant_ids,
            name="cp11-clone",
            mode=TournamentMode.CLONE,
            distributions=1,
        )
        (out / "cp11-clone.json").write_text(
            json.dumps(artifacts["clone"], indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {k: v for k, v in artifacts["clone"].items() if k != "leaderboard"}, indent=2
            )
        )

        if not args.skip_mixed:
            artifacts["mixed"] = await _run_mode(
                config,
                runner,
                edition_id,
                entrant_ids,
                name="cp11-mixed",
                mode=TournamentMode.MIXED,
                distributions=args.mixed_distributions,
            )
            (out / "cp11-mixed.json").write_text(
                json.dumps(artifacts["mixed"], indent=2), encoding="utf-8"
            )
            print(
                json.dumps(
                    {k: v for k, v in artifacts["mixed"].items() if k != "leaderboard"},
                    indent=2,
                )
            )

        # Certification is a P10 concept reserved to the official holdout; the
        # development runs above are verified but never certified.
        artifacts["official"] = await _run_mode(
            config,
            runner,
            edition_id,
            entrant_ids,
            name="cp11-official",
            mode=TournamentMode.CLONE,
            distributions=1,
            execution_class=ExecutionClass.OFFICIAL,
            sizing_reference=artifacts["clone"]["results_digest"],
        )
        (out / "cp11-official.json").write_text(
            json.dumps(artifacts["official"], indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {k: v for k, v in artifacts["official"].items() if k != "leaderboard"},
                indent=2,
            )
        )
        artifacts["env"] = {
            key: os.environ.get(key)
            for key in ("CI", "GITHUB_ACTIONS", "RUNNER_OS")
            if os.environ.get(key)
        }
        (out / "cp11-summary.json").write_text(json.dumps(artifacts, indent=2), encoding="utf-8")

    asyncio.run(_main())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
