"""Tournaments: frozen ordered snapshots, idempotent start, edition separation."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import session_scope, utcnow
from asso.arena.editions import create_edition
from asso.arena.entrant_service import EntrantService
from asso.arena.errors import (
    AdmissionRefused,
    EntrantNotRegistrable,
    SnapshotConflict,
    TournamentConflict,
)
from asso.arena.freeze import record_freeze
from asso.arena.models import (
    Entrant,
    ExecutionClass,
    Job,
    JobStatus,
    JobType,
    Role,
    TournamentMode,
    TournamentStatus,
)
from asso.arena.tournament_service import TournamentService
from tests.runtime_support import demo_package

pytestmark = pytest.mark.asyncio


def _admin() -> Actor:
    return Actor(id="admin-1", label="admin", role=Role.ADMIN, edition_id=None)


async def _aiter(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def _active_entrant(
    config: ArenaConfig, database_url: str, edition_id: str, seed: int, label: str
) -> str:
    async with session_scope(database_url) as session:
        service = EntrantService(session, config)
        entrant, _ = await service.ingest(
            actor=_admin(),
            edition_id=edition_id,
            label=label,
            stream=_aiter(demo_package(seed)),
        )
        await service.apply_validation_result(
            actor=_admin(), entrant_id=entrant.id, valid=True, manifest={"name": label}
        )
        # Test bookkeeping: this helper bypasses the runner, so the persisted
        # validation job is closed here; otherwise the shared concurrent-
        # validation quota would count every helper call in the test.
        jobs = (
            (
                await session.execute(
                    select(Job).where(
                        Job.entity_id == entrant.id, Job.job_type == JobType.VALIDATION
                    )
                )
            )
            .scalars()
            .all()
        )
        for job in jobs:
            job.status = JobStatus.COMPLETED
        await session.flush()
        return entrant.id


async def _tournament(
    config: ArenaConfig,
    edition_id: str,
    mode: TournamentMode = TournamentMode.CLONE,
    distributions: int = 2,
) -> str:
    async with session_scope(config.database_url) as session:
        tournament = await TournamentService(session, config).create(
            actor=_admin(),
            edition_id=edition_id,
            name="round-robin",
            mode=mode,
            distributions=distributions,
        )
        return tournament.id


async def _enroll(config: ArenaConfig, tournament_id: str, entrant_id: str) -> None:
    async with session_scope(config.database_url) as session:
        await TournamentService(session, config).add_entrant(
            actor=_admin(), tournament_id=tournament_id, entrant_id=entrant_id
        )


async def _fresh_edition(config: ArenaConfig) -> str:
    """An edition whose database has no recorded protocol freeze yet."""
    async with session_scope(config.database_url) as session:
        edition = await create_edition(session, f"unfrozen-{uuid.uuid4().hex[:8]}")
        return edition.id


class TestCreate:
    async def test_create_draft(self, config: ArenaConfig, edition_id: str) -> None:
        tournament_id = await _tournament(config, edition_id)
        async with session_scope(config.database_url) as session:
            tournament = await TournamentService(session, config).get_tournament(tournament_id)
        assert tournament.status == TournamentStatus.DRAFT
        assert tournament.snapshot_digest is None
        assert tournament.roster is None

    async def test_official_needs_a_sizing_reference(
        self, config: ArenaConfig, edition_id: str
    ) -> None:
        async with session_scope(config.database_url) as session:
            with pytest.raises(TournamentConflict):
                await TournamentService(session, config).create(
                    actor=_admin(),
                    edition_id=edition_id,
                    name="official",
                    mode=TournamentMode.CLONE,
                    distributions=10,
                    execution_class=ExecutionClass.OFFICIAL,
                )


class TestEnrollment:
    async def test_only_active_entrants_can_enroll(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        async with session_scope(database_url) as session:
            service = EntrantService(session, config)
            entrant, _ = await service.ingest(
                actor=_admin(),
                edition_id=edition_id,
                label="pending",
                stream=_aiter(demo_package(20)),
            )
            entrant_id = entrant.id
        tournament_id = await _tournament(config, edition_id)
        async with session_scope(database_url) as session:
            with pytest.raises(EntrantNotRegistrable):
                await TournamentService(session, config).add_entrant(
                    actor=_admin(), tournament_id=tournament_id, entrant_id=entrant_id
                )

    async def test_duplicate_label_is_refused(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        first = await _active_entrant(config, database_url, edition_id, 21, "same")
        tournament_id = await _tournament(config, edition_id)
        await _enroll(config, tournament_id, first)
        second = await _active_entrant(config, database_url, edition_id, 22, "same")
        async with session_scope(database_url) as session:
            with pytest.raises(TournamentConflict):
                await TournamentService(session, config).add_entrant(
                    actor=_admin(), tournament_id=tournament_id, entrant_id=second
                )

    async def test_entrant_from_another_edition_is_refused(
        self, config: ArenaConfig, database_url: str, edition_id: str, other_edition_id: str
    ) -> None:
        outside = await _active_entrant(config, database_url, other_edition_id, 23, "outside")
        tournament_id = await _tournament(config, edition_id)
        async with session_scope(database_url) as session:
            with pytest.raises(EntrantNotRegistrable):
                await TournamentService(session, config).add_entrant(
                    actor=_admin(), tournament_id=tournament_id, entrant_id=outside
                )


class TestStart:
    async def test_start_freezes_an_ordered_roster(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        a = await _active_entrant(config, database_url, edition_id, 30, "alpha")
        b = await _active_entrant(config, database_url, edition_id, 31, "beta")
        tournament_id = await _tournament(config, edition_id)
        await _enroll(config, tournament_id, b)
        await _enroll(config, tournament_id, a)
        async with session_scope(database_url) as session:
            tournament, job = await TournamentService(session, config).start(
                actor=_admin(), tournament_id=tournament_id
            )
            assert tournament.status == TournamentStatus.RUNNING
            assert tournament.snapshot_digest is not None
            assert [entry["label"] for entry in tournament.roster or []] == ["beta", "alpha"]
            assert job.job_type == JobType.TOURNAMENT
            assert job.snapshot_digest == tournament.snapshot_digest
            assert job.entity_id == tournament_id

    async def test_start_is_idempotent(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        a = await _active_entrant(config, database_url, edition_id, 32, "a")
        b = await _active_entrant(config, database_url, edition_id, 33, "b")
        tournament_id = await _tournament(config, edition_id)
        await _enroll(config, tournament_id, a)
        await _enroll(config, tournament_id, b)
        async with session_scope(database_url) as session:
            _, first = await TournamentService(session, config).start(
                actor=_admin(), tournament_id=tournament_id
            )
            first_id = first.id
        async with session_scope(database_url) as session:
            _, second = await TournamentService(session, config).start(
                actor=_admin(), tournament_id=tournament_id
            )
            assert second.id == first_id
        async with session_scope(database_url) as session:
            jobs = (
                (await session.execute(select(Job).where(Job.entity_id == tournament_id)))
                .scalars()
                .all()
            )
        assert len(jobs) == 1

    async def test_concurrent_start_creates_one_job(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        import asyncio

        a = await _active_entrant(config, database_url, edition_id, 34, "a")
        b = await _active_entrant(config, database_url, edition_id, 35, "b")
        tournament_id = await _tournament(config, edition_id)
        await _enroll(config, tournament_id, a)
        await _enroll(config, tournament_id, b)
        job_ids: list[str] = []

        async def start() -> None:
            async with session_scope(database_url) as session:
                try:
                    _, job = await TournamentService(session, config).start(
                        actor=_admin(), tournament_id=tournament_id
                    )
                    job_ids.append(job.id)
                except (SnapshotConflict, TournamentConflict):
                    pass

        await asyncio.gather(start(), start(), start())
        async with session_scope(database_url) as session:
            jobs = (
                (await session.execute(select(Job).where(Job.entity_id == tournament_id)))
                .scalars()
                .all()
            )
        assert len(jobs) == 1

    async def test_different_snapshot_after_start_is_409(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        a = await _active_entrant(config, database_url, edition_id, 36, "a")
        b = await _active_entrant(config, database_url, edition_id, 37, "b")
        c = await _active_entrant(config, database_url, edition_id, 38, "c")
        tournament_id = await _tournament(config, edition_id)
        await _enroll(config, tournament_id, a)
        await _enroll(config, tournament_id, b)
        async with session_scope(database_url) as session:
            await TournamentService(session, config).start(
                actor=_admin(), tournament_id=tournament_id
            )
        # A third entrant would change the snapshot of the started tournament.
        async with session_scope(database_url) as session:
            with pytest.raises(TournamentConflict):
                await TournamentService(session, config).add_entrant(
                    actor=_admin(), tournament_id=tournament_id, entrant_id=c
                )

    async def test_too_few_entrants(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        a = await _active_entrant(config, database_url, edition_id, 39, "a")
        tournament_id = await _tournament(config, edition_id)
        await _enroll(config, tournament_id, a)
        async with session_scope(database_url) as session:
            with pytest.raises(TournamentConflict):
                await TournamentService(session, config).start(
                    actor=_admin(), tournament_id=tournament_id
                )

    async def test_mixed_needs_four(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        a = await _active_entrant(config, database_url, edition_id, 40, "a")
        b = await _active_entrant(config, database_url, edition_id, 41, "b")
        c = await _active_entrant(config, database_url, edition_id, 42, "c")
        tournament_id = await _tournament(config, edition_id, mode=TournamentMode.MIXED)
        for entrant in (a, b, c):
            await _enroll(config, tournament_id, entrant)
        async with session_scope(database_url) as session:
            with pytest.raises(TournamentConflict):
                await TournamentService(session, config).start(
                    actor=_admin(), tournament_id=tournament_id
                )


class TestCalendarQuota:
    async def test_clone_plays_are_counted_before_queueing(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        from dataclasses import replace

        eight = [
            await _active_entrant(config, database_url, edition_id, 50 + index, f"m{index}")
            for index in range(8)
        ]
        tight = replace(config, max_plays_per_tournament=100)
        tournament_id = await _tournament(tight, edition_id, distributions=4)
        for entrant in eight:
            await _enroll(tight, tournament_id, entrant)
        from asso.arena.errors import QuotaExceeded

        async with session_scope(database_url) as session:
            with pytest.raises(QuotaExceeded):
                await TournamentService(session, tight).start(
                    actor=_admin(), tournament_id=tournament_id
                )
        async with session_scope(database_url) as session:
            jobs = (
                (await session.execute(select(Job).where(Job.entity_id == tournament_id)))
                .scalars()
                .all()
            )
        assert jobs == []  # nothing was queued


class TestApi:
    async def _setup(
        self, config: ArenaConfig, database_url: str, edition_id: str, count: int
    ) -> str:
        tournament_id = await _tournament(config, edition_id)
        for index in range(count):
            entrant_id = await _active_entrant(
                config, database_url, edition_id, 60 + index, f"api{index}"
            )
            await _enroll(config, tournament_id, entrant_id)
        return tournament_id

    async def test_start_returns_202_with_job(
        self,
        client: AsyncClient,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        principals: dict[str, str],
    ) -> None:
        tournament_id = await self._setup(config, database_url, edition_id, 2)
        response = await client.post(
            f"/api/v1/tournaments/{tournament_id}/start",
            headers={"Authorization": f"Bearer {principals['admin']}"},
        )
        assert response.status_code == 202
        body = response.json()
        assert body["job_status"] == "pending"
        assert body["tournament"]["status"] == "running"
        assert body["tournament"]["snapshot_digest"]

    async def test_results_before_completion_are_409(
        self,
        client: AsyncClient,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        principals: dict[str, str],
    ) -> None:
        tournament_id = await self._setup(config, database_url, edition_id, 2)
        response = await client.get(
            f"/api/v1/tournaments/{tournament_id}/results",
            headers={"Authorization": f"Bearer {principals['admin']}"},
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "results_unavailable"

    async def test_leaderboard_without_report_is_409(
        self,
        client: AsyncClient,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        principals: dict[str, str],
    ) -> None:
        tournament_id = await self._setup(config, database_url, edition_id, 2)
        response = await client.get(
            f"/api/v1/tournaments/{tournament_id}/leaderboard",
            headers={"Authorization": f"Bearer {principals['admin']}"},
        )
        assert response.status_code == 409

    async def test_create_requires_known_edition(
        self, client: AsyncClient, principals: dict[str, str]
    ) -> None:
        response = await client.post(
            "/api/v1/tournaments",
            json={
                "name": "x",
                "mode": "clone",
                "distributions": 2,
                "edition_id": "missing-edition",
            },
            headers={"Authorization": f"Bearer {principals['admin']}"},
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "edition_not_found"

    async def test_create_validates_mode_and_distributions(
        self, client: AsyncClient, principals: dict[str, str], edition_id: str
    ) -> None:
        response = await client.post(
            "/api/v1/tournaments",
            json={"name": "x", "mode": "nope", "distributions": 0, "edition_id": edition_id},
            headers={"Authorization": f"Bearer {principals['admin']}"},
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"

    async def test_coach_enrolls_only_own_entrants(
        self,
        client: AsyncClient,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        principals: dict[str, str],
    ) -> None:
        tournament_id = await self._setup(config, database_url, edition_id, 1)
        # The admin-created entrant is not owned by the coach.
        entrants = (
            await client.get(
                "/api/v1/entrants",
                params={"edition_id": edition_id},
                headers={"Authorization": f"Bearer {principals['coach']}"},
            )
        ).json()["items"]
        assert entrants
        other = await client.get(
            f"/api/v1/entrants/{entrants[0]['id']}",
            headers={"Authorization": f"Bearer {principals['coach']}"},
        )
        assert other.status_code == 200
        created = await client.post(
            "/api/v1/tournaments",
            json={
                "name": "coach-owned",
                "mode": "clone",
                "distributions": 2,
                "edition_id": edition_id,
            },
            headers={"Authorization": f"Bearer {principals['admin']}"},
        )
        coach_tournament = created.json()["id"]
        response = await client.post(
            f"/api/v1/tournaments/{coach_tournament}/entrants",
            json={"entrant_id": entrants[0]["id"]},
            headers={"Authorization": f"Bearer {principals['coach']}"},
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "entrant_not_found"
        del tournament_id


class TestOfficialAdmission:
    """An official tournament may only be queued on verified pilot evidence."""

    async def _official(
        self, config: ArenaConfig, edition_id: str, sizing_reference: str | None
    ) -> str:
        async with session_scope(config.database_url) as session:
            tournament = await TournamentService(session, config).create(
                actor=_admin(),
                edition_id=edition_id,
                name="official",
                mode=TournamentMode.CLONE,
                distributions=1,
                execution_class=ExecutionClass.OFFICIAL,
                sizing_reference=sizing_reference,
            )
            return tournament.id

    async def test_refused_without_a_reference(self, config: ArenaConfig, edition_id: str) -> None:
        from asso.arena.errors import TournamentConflict

        async with session_scope(config.database_url) as session:
            with pytest.raises(TournamentConflict):
                await TournamentService(session, config).create(
                    actor=_admin(),
                    edition_id=edition_id,
                    name="official",
                    mode=TournamentMode.CLONE,
                    distributions=1,
                    execution_class=ExecutionClass.OFFICIAL,
                )

    async def test_refused_with_an_unknown_reference(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        a = await _active_entrant(config, database_url, edition_id, 70, "a")
        b = await _active_entrant(config, database_url, edition_id, 71, "b")
        tournament_id = await self._official(config, edition_id, "f" * 64)
        await _enroll(config, tournament_id, a)
        await _enroll(config, tournament_id, b)
        async with session_scope(database_url) as session:
            with pytest.raises(AdmissionRefused):
                await TournamentService(session, config).start(
                    actor=_admin(), tournament_id=tournament_id
                )
        async with session_scope(database_url) as session:
            jobs = (
                (await session.execute(select(Job).where(Job.entity_id == tournament_id)))
                .scalars()
                .all()
            )
        assert jobs == []  # nothing was queued, the holdout was not claimed

    async def test_refused_when_the_reference_belongs_to_another_roster(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        first = await _active_entrant(config, database_url, edition_id, 72, "first")
        second = await _active_entrant(config, database_url, edition_id, 73, "second")
        dev = await _tournament(config, edition_id)
        await _enroll(config, dev, first)
        await _enroll(config, dev, second)
        digest = await _persist_development_report(config, database_url, dev, first, second)

        # A different roster cannot reuse that sizing evidence.
        other = await _active_entrant(config, database_url, edition_id, 74, "other")
        official = await self._official(config, edition_id, digest)
        await _enroll(config, official, first)
        await _enroll(config, official, other)
        async with session_scope(database_url) as session:
            with pytest.raises(AdmissionRefused):
                await TournamentService(session, config).start(
                    actor=_admin(), tournament_id=official
                )

    async def test_refused_with_a_verified_pilot_but_no_recorded_freeze(
        self, config: ArenaConfig, database_url: str
    ) -> None:
        """The protocol digest alone is not freeze provenance (ADR-0012)."""
        edition_id = await _fresh_edition(config)
        first = await _active_entrant(config, database_url, edition_id, 77, "first")
        second = await _active_entrant(config, database_url, edition_id, 78, "second")
        dev = await _tournament(config, edition_id)
        await _enroll(config, dev, first)
        await _enroll(config, dev, second)
        digest = await _persist_development_report(config, database_url, dev, first, second)

        official = await self._official(config, edition_id, digest)
        await _enroll(config, official, first)
        await _enroll(config, official, second)
        async with session_scope(database_url) as session:
            with pytest.raises(AdmissionRefused, match="freeze provenance"):
                await TournamentService(session, config).start(
                    actor=_admin(), tournament_id=official
                )
            jobs = (
                (await session.execute(select(Job).where(Job.entity_id == official)))
                .scalars()
                .all()
            )
        assert jobs == []  # nothing queued, the holdout was not claimed

    async def test_refused_with_a_freeze_tag_that_does_not_match(
        self, config: ArenaConfig, database_url: str
    ) -> None:
        from tests.test_arena.conftest import FROZEN_COMMIT

        edition_id = await _fresh_edition(config)
        first = await _active_entrant(config, database_url, edition_id, 79, "first")
        second = await _active_entrant(config, database_url, edition_id, 80, "second")
        dev = await _tournament(config, edition_id)
        digest = await _persist_development_report(config, database_url, dev, first, second)
        async with session_scope(database_url) as session:
            await record_freeze(
                session,
                tag="asso-bench-protocol-9.9.9",
                commit_sha=FROZEN_COMMIT,
                approved_by="someone",
                trusted_commit=FROZEN_COMMIT,
            )

        official = await self._official(config, edition_id, digest)
        await _enroll(config, official, first)
        await _enroll(config, official, second)
        async with session_scope(database_url) as session:
            with pytest.raises(AdmissionRefused, match="freeze provenance"):
                await TournamentService(session, config).start(
                    actor=_admin(), tournament_id=official
                )

    async def test_refused_when_the_pilot_predates_the_recorded_freeze(
        self, config: ArenaConfig, database_url: str
    ) -> None:
        from tests.test_arena.conftest import FROZEN_COMMIT, FROZEN_TAG

        edition_id = await _fresh_edition(config)
        first = await _active_entrant(config, database_url, edition_id, 81, "first")
        second = await _active_entrant(config, database_url, edition_id, 82, "second")
        dev = await _tournament(config, edition_id)
        digest = await _persist_development_report(config, database_url, dev, first, second)
        # The sign-off is recorded *after* the sizing pilot: not official.
        async with session_scope(database_url) as session:
            await record_freeze(
                session,
                tag=FROZEN_TAG,
                commit_sha=FROZEN_COMMIT,
                approved_by="late sign-off",
                trusted_commit=FROZEN_COMMIT,
                frozen_at=utcnow() + timedelta(seconds=5),
            )

        official = await self._official(config, edition_id, digest)
        await _enroll(config, official, first)
        await _enroll(config, official, second)
        async with session_scope(database_url) as session:
            with pytest.raises(AdmissionRefused, match="predates the recorded freeze"):
                await TournamentService(session, config).start(
                    actor=_admin(), tournament_id=official
                )

    async def test_accepted_with_a_verified_pilot_of_the_same_roster(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        first = await _active_entrant(config, database_url, edition_id, 75, "first")
        second = await _active_entrant(config, database_url, edition_id, 76, "second")
        dev = await _tournament(config, edition_id)
        await _enroll(config, dev, first)
        await _enroll(config, dev, second)
        digest = await _persist_development_report(config, database_url, dev, first, second)

        official = await self._official(config, edition_id, digest)
        await _enroll(config, official, first)
        await _enroll(config, official, second)
        async with session_scope(database_url) as session:
            tournament, job = await TournamentService(session, config).start(
                actor=_admin(), tournament_id=official
            )
            assert tournament.status == TournamentStatus.RUNNING
            assert job.job_type == JobType.TOURNAMENT


def _as_str(value: object) -> str:
    """Narrow the untyped report payload for the type checker."""
    assert isinstance(value, str)
    return value


async def _persist_development_report(
    config: ArenaConfig, database_url: str, tournament_id: str, first: str, second: str
) -> str:
    """Store a verified development report so it can be used as sizing evidence."""
    from asso.arena.job_service import JobService
    from asso.bench.protocol import OFFICIAL_PROTOCOL_DIGEST

    async with session_scope(database_url) as session:
        service = TournamentService(session, config)
        tournament = await service.get_tournament(tournament_id)
        tournament.status = TournamentStatus.RUNNING
        await session.flush()
        job = await JobService(session, config).enqueue(
            actor=_admin(),
            job_type=JobType.TOURNAMENT,
            entity_id=tournament_id,
            snapshot_digest="c" * 64,
            edition_id=tournament.edition_id,
            tournament_id=tournament_id,
        )
        hashes = {}
        for entrant_id in (first, second):
            entrant = await session.get(Entrant, entrant_id)
            assert entrant is not None
            hashes[entrant_id] = (entrant.label, entrant.package_sha256)
        report = {
            "mode": "clone",
            "namespace": "development",
            "protocol_digest": OFFICIAL_PROTOCOL_DIGEST,
            "results_digest": "d" * 64,
            "entrants": [
                {"name": hashes[first][0], "sha256": hashes[first][1]},
                {"name": hashes[second][0], "sha256": hashes[second][1]},
            ],
        }
        await service.complete(
            actor=_admin(),
            tournament=tournament,
            job=job,
            report_payload=report,
            verification={"numerical": "recomputed", "certified": False},
        )
        digest = str(_as_str(report["results_digest"]))
        return digest
