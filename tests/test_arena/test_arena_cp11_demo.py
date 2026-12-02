"""CP11 demo: eight distinct demo models through the real queued pipeline.

The demo exercises the vertical slice the checkpoint asks for, end to end:
upload → strict validation jobs → enrolled roster → frozen snapshot →
tournament job → runner → report persisted → API results/leaderboard. Eight
distinct ``.asso`` packages (eight archive hashes) play a clone tournament and
a balanced mixed tournament; for eight entrants a complete mixed cycle needs
210 distributions (``C(8,4) * 3`` tables), i.e. 1680 plays.

Certification is a P10 concept reserved to the **official holdout**: the
development tournaments are verified (recomputed results, full replay, no
forfeits) but never certified, and only the official run can be certified.

This test needs Linux strict isolation and is excluded from the default run
(``arena_demo`` marker). It writes the artifacts::

    pytest -m arena_demo tests/test_arena/test_arena_cp11_demo.py
"""

from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from asso.arena.auth import Actor, AuthService
from asso.arena.config import ArenaConfig
from asso.arena.database import session_scope
from asso.arena.editions import create_edition
from asso.arena.entrant_service import EntrantService
from asso.arena.execution import RosterEntry
from asso.arena.freeze import record_freeze
from asso.arena.models import ExecutionClass, Job, JobStatus, Role, TournamentMode
from asso.arena.runner import ArenaRunner
from asso.arena.tournament_service import TournamentService
from asso.bench import verify_report
from tests.runtime_support import demo_package

pytestmark = [pytest.mark.arena_demo, pytest.mark.asyncio]

ENTRANTS = 8
MIXED_DISTRIBUTIONS = 210  # C(8,4) * 3 balanced tables


@pytest.fixture(scope="module")
def artifact_dir() -> Path:
    directory = Path("var") / "cp11"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


async def _drain(runner: ArenaRunner, *, limit: int = 32) -> list[str]:
    """Run the queue until it is empty (validation jobs first, then the rest)."""
    processed: list[str] = []
    for _ in range(limit):
        job_id = await runner.process_next()
        if job_id is None:
            break
        processed.append(job_id)
    return processed


async def _upload_all(
    config: ArenaConfig, edition_id: str, admin: Actor, runner: ArenaRunner, base: int
) -> list[str]:
    ids: list[str] = []

    async def stream(data: bytes) -> AsyncIterator[bytes]:
        yield data

    for index in range(ENTRANTS):
        async with session_scope(config.database_url) as session:
            service = EntrantService(session, config)
            entrant, _created = await service.ingest(
                actor=admin,
                edition_id=edition_id,
                label=f"demo-{base + index}",
                stream=stream(demo_package(base + index)),
            )
            ids.append(entrant.id)
        # ``max_concurrent_validations`` counts pending jobs: let the runner
        # drain each strict validation before enqueueing the next upload,
        # exactly as a real class upload would.
        await _drain(runner)
    return ids


async def _entrants_state(
    config: ArenaConfig, edition_id: str, entrant_ids: list[str]
) -> list[dict[str, Any]]:
    async with session_scope(config.database_url) as session:
        service = EntrantService(session, config)
        states = []
        for entrant_id in entrant_ids:
            entrant = await service.get_entrant(entrant_id)
            states.append(
                {
                    "id": entrant.id,
                    "label": entrant.label,
                    "status": entrant.status.value,
                    "sha256": entrant.package_sha256,
                    "manifest_name": entrant.manifest_name,
                    "input_dim": entrant.input_dim,
                    "output_rank": entrant.output_rank,
                    "opset": entrant.opset,
                    "validated_at": None if entrant.validated_at is None else "set",
                }
            )
        return states


async def _roster(
    config: ArenaConfig, edition_id: str, entrant_ids: list[str]
) -> list[RosterEntry]:
    async with session_scope(config.database_url) as session:
        service = EntrantService(session, config)
        entries = []
        for entrant_id in entrant_ids:
            entrant = await service.get_entrant(entrant_id)
            entries.append(
                RosterEntry(
                    entrant_id=entrant.id,
                    label=entrant.label,
                    package_sha256=entrant.package_sha256,
                )
            )
        return entries


async def _create_and_start(
    config: ArenaConfig,
    edition_id: str,
    admin: Actor,
    roster: list[RosterEntry],
    *,
    name: str,
    mode: TournamentMode,
    distributions: int,
    execution_class: ExecutionClass = ExecutionClass.DEVELOPMENT,
    sizing_reference: str | None = None,
) -> tuple[str, str]:
    async with session_scope(config.database_url) as session:
        service = TournamentService(session, config)
        tournament = await service.create(
            actor=admin,
            edition_id=edition_id,
            name=name,
            mode=mode,
            distributions=distributions,
            execution_class=execution_class,
            sizing_reference=sizing_reference,
        )
        for entry in roster:
            await service.add_entrant(
                actor=admin, tournament_id=tournament.id, entrant_id=entry.entrant_id
            )
        started, job = await service.start(actor=admin, tournament_id=tournament.id)
        return started.id, job.id


async def _state(
    config: ArenaConfig, tournament_id: str, job_id: str
) -> tuple[str, str, dict[str, Any], dict[str, Any]]:
    async with session_scope(config.database_url) as session:
        service = TournamentService(session, config)
        tournament = await service.get_tournament(tournament_id)
        report = await service.get_report(tournament_id)
        job = await session.get(Job, job_id)
        assert job is not None
        payload = {} if report is None else dict(report.payload)
        verification = {} if report is None else dict(report.verification)
        return job.status.value, tournament.status.value, payload, verification


async def _bootstrap(config: ArenaConfig, app: FastAPI) -> tuple[str, Actor, dict[str, str]]:
    """Edition (with genesis anchor) plus admin/coach credentials for the API."""
    del app
    async with session_scope(config.database_url) as session:
        edition = await create_edition(session, "cp11-demo")
        edition_id = edition.id
        # The signed-off ADR-0012 tag predates every pilot and tournament.
        await record_freeze(
            session,
            tag="asso-bench-protocol-0.1.0",
            commit_sha="a" * 40,
            approved_by="cp11-demo-sign-off",
            trusted_commit="a" * 40,
        )
        auth = AuthService(session)
        admin_principal, admin_token = await auth.provision(
            label="cp11-admin", role=Role.ADMIN, edition_id=None
        )
        _coach, coach_token = await auth.provision(
            label="cp11-coach", role=Role.COACH, edition_id=edition_id
        )
    admin = Actor(id=admin_principal.id, label="cp11-admin", role=Role.ADMIN, edition_id=None)
    return edition_id, admin, {"admin": admin_token, "coach": coach_token}


async def _development_tournament(
    config: ArenaConfig,
    edition_id: str,
    admin: Actor,
    runner: ArenaRunner,
    roster: list[RosterEntry],
    *,
    mode: TournamentMode,
    distributions: int,
    name: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run a development tournament; return (summary, full P10 report)."""
    tournament_id, job_id = await _create_and_start(
        config, edition_id, admin, roster, name=name, mode=mode, distributions=distributions
    )
    processed = await _drain(runner)
    assert job_id in processed
    status, tournament_status, payload, verification = await _state(config, tournament_id, job_id)
    assert status == JobStatus.COMPLETED.value
    assert tournament_status == "completed"
    assert payload, "the runner must persist the P10 report"
    verify_report(payload)  # independent recomputation from the stored report
    assert payload["namespace"] == "development"
    assert payload["registration"] is None
    assert verification["numerical"] == "recomputed"
    assert verification["forfeits_not_replayed"] == 0
    assert verification["replay_coverage"] == "full"
    assert payload["certification"]["claimed"] is False
    assert verification["certified"] is False
    summary = {
        "tournament_id": tournament_id,
        "job_id": job_id,
        "mode": payload["mode"],
        "execution_class": "development",
        "entrants": len(payload["entrants"]),
        "distinct_hashes": len({entry["sha256"] for entry in payload["entrants"]}),
        "distributions": payload["distributions"],
        "plays": len(payload["plays"]),
        "forfeits": len((payload.get("operational") or {}).get("forfeit_audit", [])),
        "results_digest": payload["results_digest"],
        "verified": verification["ok"],
        "certified": verification["certified"],
        "elapsed_s": (payload.get("operational") or {}).get("elapsed_s"),
        "verification": verification,
        "leaderboard": payload["results"]["leaderboard"],
        "blocks": payload["results"]["blocks"],
    }
    return summary, payload


async def test_cp11_queued_clone_and_mixed(
    config: ArenaConfig, app: FastAPI, client: AsyncClient, artifact_dir: Path
) -> None:
    """Upload → validation jobs → clone and mixed tournaments through the queue."""
    edition_id, admin, tokens = await _bootstrap(config, app)
    runner = ArenaRunner(config)
    entrant_ids = await _upload_all(config, edition_id, admin, runner, base=1000)

    # 1. Persisted strict validation jobs, executed by the runner.
    await _drain(runner)
    states = await _entrants_state(config, edition_id, entrant_ids)
    assert all(state["status"] == "active" for state in states), states
    assert all(state["validated_at"] == "set" for state in states), states
    assert all(state["input_dim"] for state in states), states
    assert all(state["manifest_name"] == state["label"] for state in states), states
    assert all(state["output_rank"] == 1 for state in states), states
    assert all(state["opset"] == 17 for state in states), states
    assert len({state["sha256"] for state in states}) == ENTRANTS
    async with session_scope(config.database_url) as session:
        validation_jobs = (
            (
                await session.execute(
                    select(Job).where(Job.snapshot_digest.in_([s["sha256"] for s in states]))
                )
            )
            .scalars()
            .all()
        )
        assert all(job.status == JobStatus.COMPLETED for job in validation_jobs)
        assert len(validation_jobs) == ENTRANTS

    # The validated metadata reaches the registry through the worker and is
    # visible over HTTP (review recheck of 5218536: it was null).
    headers = {"Authorization": f"Bearer {tokens['coach']}"}
    listed = await client.get(
        "/api/v1/entrants", params={"edition_id": edition_id}, headers=headers
    )
    assert listed.status_code == 200
    exposed = {item["id"]: item for item in listed.json()["items"]}
    for state in states:
        row = exposed[state["id"]]
        assert row["manifest_name"] == state["label"]
        assert row["input_dim"] == state["input_dim"]
        assert row["output_rank"] == 1
        assert row["opset"] == 17

    roster = await _roster(config, edition_id, entrant_ids)

    # 2. Clone, then mixed, through the queue; read the results over HTTP.
    clone, clone_report = await _development_tournament(
        config,
        edition_id,
        admin,
        runner,
        roster,
        mode=TournamentMode.CLONE,
        distributions=1,
        name="cp11-clone",
    )
    assert clone["plays"] == ENTRANTS * (ENTRANTS - 1) // 2 * 8  # 28 pairs * 8 seatings

    headers = {"Authorization": f"Bearer {tokens['coach']}"}
    results = await client.get(
        f"/api/v1/tournaments/{clone['tournament_id']}/results", headers=headers
    )
    assert results.status_code == 200
    assert results.json()["results_digest"] == clone["results_digest"]
    board = await client.get(
        f"/api/v1/tournaments/{clone['tournament_id']}/leaderboard", headers=headers
    )
    assert board.status_code == 200
    assert len(board.json()["leaderboard"]) == ENTRANTS

    mixed, mixed_report = await _development_tournament(
        config,
        edition_id,
        admin,
        runner,
        roster,
        mode=TournamentMode.MIXED,
        distributions=MIXED_DISTRIBUTIONS,
        name="cp11-mixed",
    )
    assert mixed["plays"] == MIXED_DISTRIBUTIONS * 8  # 1680 plays
    assert mixed["blocks"] == MIXED_DISTRIBUTIONS
    assert len(mixed["leaderboard"]) == ENTRANTS

    for mode, artifact, report in (
        ("clone", clone, clone_report),
        ("mixed", mixed, mixed_report),
    ):
        (artifact_dir / f"{mode}.json").write_text(json.dumps(artifact, indent=2), encoding="utf-8")
        # Retain the complete P10 report (plays and action logs) so the
        # artifact can be replayed stand-alone (review recheck of bf66c42).
        assert report["plays"] and any(play.get("actions") for play in report["plays"])
        (artifact_dir / f"{mode}-report.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
    print(json.dumps({k: clone[k] for k in ("plays", "results_digest")}, indent=2))
    print(json.dumps({k: mixed[k] for k in ("plays", "results_digest")}, indent=2))
    print(sys.version)


async def test_cp11_official_holdout_is_certified(
    config: ArenaConfig, app: FastAPI, artifact_dir: Path
) -> None:
    """A separate official check: only the holdout can be certified."""
    edition_id, admin, _tokens = await _bootstrap(config, app)
    runner = ArenaRunner(config)
    entrant_ids = await _upload_all(config, edition_id, admin, runner, base=1100)
    await _drain(runner)
    roster = await _roster(config, edition_id, entrant_ids)

    pilot, _pilot_report = await _development_tournament(
        config,
        edition_id,
        admin,
        runner,
        roster,
        mode=TournamentMode.CLONE,
        distributions=1,
        name="cp11-pilot",
    )
    tournament_id, job_id = await _create_and_start(
        config,
        edition_id,
        admin,
        roster,
        name="cp11-official",
        mode=TournamentMode.CLONE,
        distributions=1,
        execution_class=ExecutionClass.OFFICIAL,
        sizing_reference=pilot["results_digest"],
    )
    processed = await _drain(runner)
    assert job_id in processed
    status, tournament_status, payload, verification = await _state(config, tournament_id, job_id)
    assert status == JobStatus.COMPLETED.value
    assert tournament_status == "completed"
    assert payload["namespace"] == "holdout"
    assert payload["registration"] is not None
    assert verification["registration"] == "verified against the holdout ledger"
    assert verification["numerical"] == "recomputed"
    assert verification["forfeits_not_replayed"] == 0
    assert verification["replay_coverage"] == "full"
    assert verification["certification_claim"] is True
    # Strict isolation on Linux: every entrant is certified, so the report is.
    assert verification["certified"] is True

    artifact = {
        "tournament_id": tournament_id,
        "job_id": job_id,
        "mode": payload["mode"],
        "execution_class": "official",
        "entrants": len(payload["entrants"]),
        "distinct_hashes": len({entry["sha256"] for entry in payload["entrants"]}),
        "distributions": payload["distributions"],
        "plays": len(payload["plays"]),
        "forfeits": len((payload.get("operational") or {}).get("forfeit_audit", [])),
        "results_digest": payload["results_digest"],
        "plan_digest": payload["registration"]["plan_digest"],
        "certified": verification["certified"],
        "verification": verification,
        "leaderboard": payload["results"]["leaderboard"],
    }
    (artifact_dir / "official.json").write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    print(json.dumps({k: artifact[k] for k in ("plays", "results_digest", "certified")}, indent=2))
