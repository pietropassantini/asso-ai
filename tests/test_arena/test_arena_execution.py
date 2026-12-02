"""Real execution: P10 scheduling, real plays, verified reports, official ledger.

These tests exercise the actual play path (engine + ONNX models from real
``.asso`` packages) through :func:`asso.arena.execution.execute_tournament`.
Where strict isolation is not available (non-Linux) the entrant loader is
patched to the runtime's diagnostic isolation, which still executes the
model in a contained child process; the Linux-only tests assert the real
strict/certified contract.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from asso.arena import execution
from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import session_scope
from asso.arena.entrant_service import EntrantService
from asso.arena.execution import RosterEntry
from asso.arena.models import Role, TournamentMode
from asso.arena.runner import ArenaRunner
from asso.arena.tournament_service import TournamentService
from asso.bench.runner import Entrant
from tests.runtime_support import demo_package
from tests.test_arena.conftest import LINUX

pytestmark = pytest.mark.asyncio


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


class TestRunnerEndToEnd:
    async def test_completed_tournament_is_persisted_with_report(
        self,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Upload -> enroll -> start -> runner -> report in the DB."""
        if not LINUX:
            from asso.bench.runner import open_package_entrant as real_open

            def open_diagnostic(data: bytes, name: str, stack: ExitStack, **kwargs: Any) -> Entrant:
                kwargs.pop("isolation", None)
                return real_open(data, name, stack, isolation="diagnostic", **kwargs)

            monkeypatch.setattr(execution, "open_package_entrant", open_diagnostic)

        async with session_scope(database_url) as session:
            entrants = EntrantService(session, config)
            tournament_service = TournamentService(session, config)
            created = await tournament_service.create(
                actor=_admin(),
                edition_id=edition_id,
                name="e2e",
                mode=TournamentMode.CLONE,
                distributions=1,
            )
            for index in range(2):
                entrant, _ = await entrants.ingest(
                    actor=_admin(),
                    edition_id=edition_id,
                    label=f"e2e-{index}",
                    stream=_aiter(demo_package(500 + index)),
                )
                await entrants.apply_validation_result(
                    actor=_admin(),
                    entrant_id=entrant.id,
                    valid=True,
                    manifest={"name": entrant.label},
                )
                await tournament_service.add_entrant(
                    actor=_admin(), tournament_id=created.id, entrant_id=entrant.id
                )
            tournament, job = await tournament_service.start(
                actor=_admin(), tournament_id=created.id
            )
            tournament_id = tournament.id
            job_id = job.id

        # Drain the queue: two validation jobs, then the tournament job.
        runner = ArenaRunner(config)
        for _ in range(6):
            if await runner.process_next() is None:
                break

        async with session_scope(database_url) as session:
            service = TournamentService(session, config)
            refreshed = await service.get_tournament(tournament_id)
            report = await service.get_report(tournament_id)
            stored_job = await session.get(
                __import__("asso.arena.models", fromlist=["Job"]).Job, job_id
            )
        assert refreshed.status.value == "completed"
        assert report is not None
        assert report.results_digest == dict(report.payload)["results_digest"]
        assert report.mode == "clone"
        payload: dict[str, Any] = dict(report.payload)
        results = payload["results"]
        assert isinstance(results, dict) and results["leaderboard"]
        assert stored_job is not None and stored_job.status.value == "completed"
        assert stored_job.lease_token is None

    async def test_results_endpoint_serves_the_published_report(
        self,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        principals: dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
        client: AsyncClient,
    ) -> None:
        if not LINUX:
            from asso.bench.runner import open_package_entrant as real_open

            def open_diagnostic(data: bytes, name: str, stack: ExitStack, **kwargs: Any) -> Entrant:
                kwargs.pop("isolation", None)
                return real_open(data, name, stack, isolation="diagnostic", **kwargs)

            monkeypatch.setattr(execution, "open_package_entrant", open_diagnostic)

        async with session_scope(database_url) as session:
            entrants = EntrantService(session, config)
            tournaments = TournamentService(session, config)
            tournament = await tournaments.create(
                actor=_admin(),
                edition_id=edition_id,
                name="api-e2e",
                mode=TournamentMode.CLONE,
                distributions=1,
            )
            for index in range(2):
                entrant, _ = await entrants.ingest(
                    actor=_admin(),
                    edition_id=edition_id,
                    label=f"api-{index}",
                    stream=_aiter(demo_package(600 + index)),
                )
                await entrants.apply_validation_result(
                    actor=_admin(),
                    entrant_id=entrant.id,
                    valid=True,
                    manifest={"name": entrant.label},
                )
                await tournaments.add_entrant(
                    actor=_admin(), tournament_id=tournament.id, entrant_id=entrant.id
                )
            started, _ = await tournaments.start(actor=_admin(), tournament_id=tournament.id)
            tournament_id = started.id

        runner = ArenaRunner(config)
        for _ in range(6):
            if await runner.process_next() is None:
                break

        auth = {"Authorization": f"Bearer {principals['student']}"}
        results = await client.get(f"/api/v1/tournaments/{tournament_id}/results", headers=auth)
        assert results.status_code == 200
        body = results.json()
        assert body["certified"] is False  # diagnostic isolation is never certified
        assert body["results_digest"]
        assert body["verification"]["numerical"] == "recomputed"

        board = await client.get(f"/api/v1/tournaments/{tournament_id}/leaderboard", headers=auth)
        assert board.status_code == 200
        entries = board.json()["leaderboard"]
        assert len(entries) == 2
        assert {entry["rank"] for entry in entries} == {1, 2}
        assert all(entry["entrant_id"] for entry in entries)
        assert all(len(entry["rating_ci"]) == 2 for entry in entries)


class TestAuditTrail:
    async def test_mutations_are_audited_without_secrets(
        self,
        client: AsyncClient,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        principals: dict[str, str],
    ) -> None:
        response = await client.post(
            "/api/v1/entrants",
            files={"file": ("a.asso", demo_package(700), "application/octet-stream")},
            data={"edition_id": edition_id, "label": "audited"},
            headers={"Authorization": f"Bearer {principals['coach']}"},
        )
        assert response.status_code == 202
        audit = await client.get(
            "/api/v1/audit", headers={"Authorization": f"Bearer {principals['admin']}"}
        )
        assert audit.status_code == 200
        items = audit.json()["items"]
        actions = {item["action"] for item in items}
        assert "entrant.ingest" in actions
        text = json.dumps(items)
        assert principals["coach"] not in text
        assert demo_package(700).hex()[:16] not in text

    async def test_archived_entrant_is_audited(
        self, client: AsyncClient, principals: dict[str, str], edition_id: str
    ) -> None:
        created = await client.post(
            "/api/v1/entrants",
            files={"file": ("b.asso", demo_package(701), "application/octet-stream")},
            data={"edition_id": edition_id, "label": "to-archive"},
            headers={"Authorization": f"Bearer {principals['admin']}"},
        )
        entrant_id = created.json()["id"]
        archived = await client.delete(
            f"/api/v1/entrants/{entrant_id}",
            headers={"Authorization": f"Bearer {principals['admin']}"},
        )
        assert archived.status_code == 200
        assert archived.json()["status"] == "archived"
        audit = await client.get(
            "/api/v1/audit",
            params={"action": "entrant.archive"},
            headers={"Authorization": f"Bearer {principals['admin']}"},
        )
        assert audit.json()["total"] == 1
