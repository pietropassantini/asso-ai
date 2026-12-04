"""P13 CP13 - concurrency of the proposed pilot class: 12 learners at once.

The same scenario runs on SQLite (always) and on PostgreSQL (``arena_postgres``,
CI job and local database). Roles follow ADR-0013: the 12 learners are
``student`` principals (read-only), the teacher uploads their models, all at
the same time. Validation jobs are queued, not run: the runner is serial by
design, so the scenario measures ingestion, quotas, reads and isolation under
simultaneous load.
"""

from __future__ import annotations

from dataclasses import replace

import httpx
import pytest
from sqlalchemy import func, select

from asso.arena.app import create_app
from asso.arena.auth import AuthService
from asso.arena.config import ArenaConfig
from asso.arena.database import dispose, session_scope
from asso.arena.models import Entrant, Job, JobType, Role
from infra.tools.loadtest import LoadReport, run_class
from tests.runtime_support import demo_package
from tests.test_arena.test_arena_postgres import (  # noqa: F401  (fixtures)
    migrated_postgres,
    pg_config,
    pg_edition,
    postgres_url,
)

CLASS_SIZE = 12
P95_BUDGET_S = 5.0  # in-process on a developer machine; the deployed budget is stricter


async def _provision(database_url: str, edition_id: str) -> tuple[dict[str, str], str]:
    students: dict[str, str] = {}
    async with session_scope(database_url) as session:
        service = AuthService(session)
        for index in range(CLASS_SIZE):
            learner = f"learner-{index:02d}"
            _principal, token = await service.provision(
                label=learner, role=Role.STUDENT, edition_id=edition_id
            )
            students[learner] = token
        _coach, coach_token = await service.provision(
            label="teacher", role=Role.COACH, edition_id=edition_id
        )
    return students, coach_token


async def _scenario(config: ArenaConfig, edition_id: str) -> LoadReport:
    students, coach_token = await _provision(config.database_url, edition_id)
    packages = {learner: demo_package(index) for index, learner in enumerate(sorted(students))}
    app = create_app(config)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://arena"
    ) as client:
        return await run_class(
            client,
            student_tokens=students,
            coach_token=coach_token,
            edition_id=edition_id,
            packages=packages,
        )


async def _assert_consistent(config: ArenaConfig, uploaded: int) -> None:
    """One entrant and one validation job per accepted upload; no student write landed."""
    async with session_scope(config.database_url) as session:
        entrants = (await session.execute(select(func.count()).select_from(Entrant))).scalar_one()
        jobs = (
            await session.execute(
                select(func.count()).select_from(Job).where(Job.job_type == JobType.VALIDATION)
            )
        ).scalar_one()
        labels = (await session.execute(select(Entrant.label))).scalars().all()
    assert entrants == uploaded
    assert jobs == uploaded
    assert len(set(labels)) == uploaded, "an upload was recorded twice"
    assert "intruder" not in labels, "a student upload was accepted"


def _class_config(base: ArenaConfig) -> ArenaConfig:
    """The class settings of infra/compose.yml (validation queue sized for 12)."""
    return replace(base, max_concurrent_validations=CLASS_SIZE, max_queued_jobs=200)


@pytest.mark.asyncio
async def test_twelve_students_and_teacher_uploads_at_once(
    config: ArenaConfig, edition_id: str
) -> None:
    report = await _scenario(_class_config(config), edition_id)
    assert report.students == CLASS_SIZE
    assert report.verdict(p95_budget_s=P95_BUDGET_S, uploads=CLASS_SIZE) == []
    assert report.uploaded == CLASS_SIZE and report.rejected == 0
    await _assert_consistent(config, CLASS_SIZE)


@pytest.mark.asyncio
async def test_default_validation_quota_pushes_back_with_429_not_errors(
    config: ArenaConfig, edition_id: str
) -> None:
    """The stock quota (2 concurrent validations) must degrade to documented 429s."""
    report = await _scenario(config, edition_id)
    assert report.server_errors == 0 and report.unexpected == 0 and report.leaks == 0
    assert report.uploaded + report.rejected == CLASS_SIZE
    assert report.uploaded >= 1
    assert report.rejected >= 1, "the shared validation quota must bite under load"
    await _assert_consistent(config, report.uploaded)


@pytest.mark.asyncio
async def test_a_leaking_endpoint_would_be_reported() -> None:
    """Negative: the verdict flags a student reaching a teacher-only endpoint."""
    leaky = LoadReport(12, 100, 0, 0, 2, 12, 0, 0.01, 0.02)
    assert any("teacher-only" in problem for problem in leaky.verdict(p95_budget_s=1, uploads=12))
    slow = LoadReport(12, 100, 0, 0, 0, 12, 0, 0.5, 3.0)
    assert any("p95" in problem for problem in slow.verdict(p95_budget_s=1, uploads=12))
    errors = LoadReport(12, 100, 3, 1, 0, 11, 0, 0.01, 0.02)
    assert len(errors.verdict(p95_budget_s=1, uploads=12)) == 3


@pytest.mark.asyncio
@pytest.mark.arena_postgres
async def test_twelve_students_on_postgresql(pg_config: ArenaConfig, pg_edition: str) -> None:  # noqa: F811
    config = _class_config(pg_config)
    report = await _scenario(config, pg_edition)
    assert report.verdict(p95_budget_s=P95_BUDGET_S, uploads=CLASS_SIZE) == []
    await _assert_consistent(config, CLASS_SIZE)


@pytest.mark.asyncio
@pytest.mark.arena_postgres
async def test_default_quota_on_postgresql(pg_config: ArenaConfig, pg_edition: str) -> None:  # noqa: F811
    report = await _scenario(pg_config, pg_edition)
    assert report.server_errors == 0 and report.unexpected == 0 and report.leaks == 0
    assert report.uploaded + report.rejected == CLASS_SIZE
    await _assert_consistent(pg_config, report.uploaded)
    await dispose(pg_config.database_url)
