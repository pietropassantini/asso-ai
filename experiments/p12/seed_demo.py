"""P12 demo data: a local Arena database the UI can be tried against.

Creates, under ``var/p12-demo/`` (gitignored):

- a SQLite database with one edition and admin/coach/student principals,
  whose one-time tokens are written to ``var/p12-demo/tokens.json``;
- two **completed development** tournaments (clone and mixed) whose reports
  are produced by the real P10 bench (``run_bench`` + ``build_report(logs=True)``)
  and checked with ``verify_report`` before they are persisted;
- one draft tournament with active entrants to enroll (demo ``.asso``
  packages, validation outcome applied directly: there is no runner here);
- one running tournament (no report: its plays must stay hidden).

Run from the repository root with ``python -m experiments.p12.seed_demo``, then
serve it with::

    ARENA_DATABASE_URL=sqlite+aiosqlite:///var/p12-demo/arena.db \\
    ARENA_STORAGE_DIR=var/p12-demo/storage \\
    python -m asso.arena.server --port 8000

Teaching/demo only: baselines stand in for learners' models.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from sqlalchemy import select

from asso.arena.auth import Actor, AuthService
from asso.arena.config import ArenaConfig
from asso.arena.database import create_all, dispose, session_scope
from asso.arena.editions import create_edition
from asso.arena.entrant_service import EntrantService
from asso.arena.job_service import JobService
from asso.arena.models import (
    ExecutionClass,
    Job,
    JobStatus,
    JobType,
    Role,
    TournamentMode,
    TournamentStatus,
)
from asso.arena.tournament_service import TournamentService
from asso.bench import BenchProtocol, baseline_entrant, build_report, run_bench, verify_report
from tests.runtime_support import demo_package

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "var" / "p12-demo"
DEMO_PROTOCOL = BenchProtocol(
    bootstrap_resamples=200, permutation_resamples=199, rating_resamples=50
)
ADMIN = Actor(id="seed:admin", label="seed", role=Role.ADMIN, edition_id=None)


async def _bytes(data: bytes) -> AsyncIterator[bytes]:
    yield data


def _report(mode: str, field: list[tuple[str, str, int]], distributions: int) -> dict[str, Any]:
    entrants = [baseline_entrant(kind, seed=seed, label=label) for label, kind, seed in field]
    run = run_bench(
        entrants,
        mode=mode,  # type: ignore[arg-type]
        namespace="development",
        distributions=distributions,
        protocol=DEMO_PROTOCOL,
    )
    report = build_report(run, logs=True)
    verification = verify_report(report)
    report["_verification"] = verification
    return report


async def _completed(
    config: ArenaConfig, edition_id: str, name: str, mode: TournamentMode, report: dict[str, Any]
) -> str:
    verification = report.pop("_verification")
    async with session_scope(config.database_url) as session:
        service = TournamentService(session, config)
        tournament = await service.create(
            actor=ADMIN,
            edition_id=edition_id,
            name=name,
            mode=mode,
            distributions=int(report["distributions"]),
            execution_class=ExecutionClass.DEVELOPMENT,
            description="Demo P12: baseline P04 al posto dei modelli dei discenti.",
        )
        tournament.status = TournamentStatus.RUNNING
        tournament.roster = [
            {"entrant_id": f"demo-{e['name']}", "label": e["name"], "package_sha256": e["sha256"]}
            for e in report["entrants"]
        ]
        await session.flush()
        job = await JobService(session, config).enqueue(
            actor=ADMIN,
            job_type=JobType.TOURNAMENT,
            entity_id=tournament.id,
            snapshot_digest=report["results_digest"],
            edition_id=edition_id,
            tournament_id=tournament.id,
        )
        await service.complete(
            actor=ADMIN,
            tournament=tournament,
            job=job,
            report_payload=report,
            verification=verification,
        )
        return tournament.id


async def seed(out: Path) -> dict[str, str]:
    if out.exists():
        shutil.rmtree(out)
    (out / "storage").mkdir(parents=True)
    url = f"sqlite+aiosqlite:///{(out / 'arena.db').as_posix()}"
    config = ArenaConfig(database_url=url, storage_dir=out / "storage")
    await create_all(url)

    tokens: dict[str, str] = {}
    async with session_scope(url) as session:
        edition = await create_edition(session, "Corso pilota 2027")
        edition_id = edition.id
        auth = AuthService(session)
        for label, role in (
            ("Admin", Role.ADMIN),
            ("Docente", Role.COACH),
            ("Pietra", Role.STUDENT),
        ):
            _principal, token = await auth.provision(
                label=label, role=role, edition_id=None if role == Role.ADMIN else edition_id
            )
            tokens[role.value] = token
    tokens["edition_id"] = edition_id

    clone = _report(
        "clone", [("Kai", "classic", 0), ("Minerva", "greedy", 0), ("Marco", "random", 0)], 4
    )
    await _completed(config, edition_id, "Rookie Cup", TournamentMode.CLONE, clone)
    mixed = _report(
        "mixed",
        [
            ("Kai", "classic", 0),
            ("Minerva", "greedy", 0),
            ("Marco", "random", 0),
            ("Aurora", "random", 7),
        ],
        3,
    )
    await _completed(config, edition_id, "Neural Cup", TournamentMode.MIXED, mixed)

    async with session_scope(url) as session:
        entrants = EntrantService(session, config)
        for seed_value, label in ((1, "Kai v2"), (2, "Minerva-dqn"), (3, "Orione")):
            entrant, _ = await entrants.ingest(
                actor=ADMIN,
                edition_id=edition_id,
                label=label,
                stream=_bytes(demo_package(seed_value)),
            )
            await entrants.apply_validation_result(
                actor=ADMIN, entrant_id=entrant.id, valid=True, manifest={"name": label}
            )
            # No runner here: close the validation job so the concurrency quota frees up.
            query = select(Job).where(Job.job_type == JobType.VALIDATION)
            for job in (await session.execute(query)).scalars():
                job.status = JobStatus.COMPLETED
            await session.flush()
        tournaments = TournamentService(session, config)
        await tournaments.create(
            actor=ADMIN,
            edition_id=edition_id,
            name="Evolution Cup",
            mode=TournamentMode.CLONE,
            distributions=50,
        )
        running = await tournaments.create(
            actor=ADMIN,
            edition_id=edition_id,
            name="Grand Championship prova",
            mode=TournamentMode.MIXED,
            distributions=210,
        )
        running.status = TournamentStatus.RUNNING
        await session.flush()

    await dispose(url)
    (out / "tokens.json").write_text(json.dumps(tokens, indent=2), encoding="utf-8")
    return tokens


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    tokens = asyncio.run(seed(args.out))
    print(
        f"seeded {args.out} (edition {tokens['edition_id']}); tokens in {args.out / 'tokens.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
