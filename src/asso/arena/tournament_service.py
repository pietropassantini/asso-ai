"""Tournament lifecycle: enrollment, frozen snapshots, idempotent start.

A start freezes the **ordered roster** (entrant id, label, archive hash),
mode, distributions, protocol digest and execution class into a snapshot
digest and enqueues exactly one job per tournament (unique constraint on
``(tournament, snapshot)``). Starting again with the same snapshot returns
the existing job (idempotent); a different snapshot of a started
tournament is a 409. Results and leaderboards come from the stored P10
report only.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from asso.bench.protocol import OFFICIAL_PROTOCOL_DIGEST, sha256_json

from .audit import AuditService
from .auth import Actor
from .config import ArenaConfig
from .database import db_clock
from .entrant_service import EntrantService, validate_label
from .errors import (
    AdmissionRefused,
    EntrantNotRegistrable,
    ResultsUnavailable,
    SnapshotConflict,
    TournamentConflict,
    TournamentNotFound,
)
from .freeze import check_freeze_chronology, require_official_freeze
from .job_service import JobService
from .models import (
    Enrollment,
    Entrant,
    ExecutionClass,
    Job,
    JobType,
    Report,
    Tournament,
    TournamentMode,
    TournamentStatus,
)
from .quota import QuotaService

_MIN_ENTRANTS = {"clone": 2, "mixed": 4}


def roster_snapshot(
    mode: TournamentMode,
    distributions: int,
    execution_class: ExecutionClass,
    roster: list[dict[str, str]],
) -> dict[str, Any]:
    """The frozen tournament snapshot (canonical JSON, hashed by SHA-256)."""
    return {
        "mode": mode.value,
        "distributions": distributions,
        "execution_class": execution_class.value,
        "protocol_digest": OFFICIAL_PROTOCOL_DIGEST,
        "roster": [
            {
                "entrant_id": entry["entrant_id"],
                "label": entry["label"],
                "package_sha256": entry["package_sha256"],
            }
            for entry in roster
        ],
    }


class TournamentService:
    def __init__(self, session: AsyncSession, config: ArenaConfig) -> None:
        self._session = session
        self._config = config
        self._audit = AuditService(session)
        self._quotas = QuotaService(session, config)
        self._jobs = JobService(session, config)
        self._entrants = EntrantService(session, config)

    async def create(
        self,
        *,
        actor: Actor,
        edition_id: str,
        name: str,
        mode: TournamentMode,
        distributions: int,
        execution_class: ExecutionClass = ExecutionClass.DEVELOPMENT,
        description: str | None = None,
        sizing_reference: str | None = None,
    ) -> Tournament:
        name = validate_label(name)
        await self._quotas.check_tournament_creation(edition_id)
        if mode.value not in _MIN_ENTRANTS:
            raise TournamentConflict(f"unknown mode {mode.value}")
        if execution_class == ExecutionClass.OFFICIAL and not sizing_reference:
            raise TournamentConflict(
                "an official tournament needs the approved pilot sizing reference"
            )
        tournament = Tournament(
            id=str(uuid.uuid4()),
            edition_id=edition_id,
            created_by=actor.id,
            name=name,
            description=description,
            mode=mode,
            distributions=distributions,
            execution_class=execution_class,
            sizing_reference=sizing_reference,
            status=TournamentStatus.DRAFT,
        )
        self._session.add(tournament)
        await self._session.flush()
        await self._audit.record(
            actor=actor,
            action="tournament.create",
            resource_type="tournament",
            resource_id=tournament.id,
            edition_id=edition_id,
            detail={"mode": mode.value, "distributions": distributions},
        )
        return tournament

    async def add_entrant(
        self,
        *,
        actor: Actor,
        tournament_id: str,
        entrant_id: str,
    ) -> Tournament:
        """Enroll one entrant (draft only; active, same edition, unique label)."""
        tournament = await self.get_tournament(tournament_id)
        if tournament.status != TournamentStatus.DRAFT:
            raise TournamentConflict(
                f"tournament {tournament_id} is already {tournament.status.value}"
            )
        entrant = await self._entrants.get_entrant(entrant_id)
        if entrant.edition_id != tournament.edition_id:
            raise EntrantNotRegistrable(entrant_id, "entrant belongs to another edition")
        await self._entrants.ensure_registrable(entrant)
        current = await self.roster_entries(tournament_id)
        labels = {entry["label"] for entry in current}
        if entrant.label in labels:
            raise TournamentConflict(f"label {entrant.label!r} already enrolled")
        enrollment = Enrollment(
            tournament_id=tournament_id,
            entrant_id=entrant_id,
            position=len(current),
        )
        self._session.add(enrollment)
        await self._session.flush()
        await self._audit.record(
            actor=actor,
            action="tournament.enroll",
            resource_type="tournament",
            resource_id=tournament_id,
            edition_id=tournament.edition_id,
            detail={"entrant_id": entrant_id, "label": entrant.label},
        )
        return tournament

    async def start(
        self,
        *,
        actor: Actor,
        tournament_id: str,
        correlation_id: str | None = None,
    ) -> tuple[Tournament, Job]:
        """Freeze the snapshot and start, idempotently.

        Same snapshot → the existing job is returned; a different snapshot of
        a started tournament raises :class:`SnapshotConflict` (409).
        """
        # Row lock serializes concurrent starts (PostgreSQL; SQLite is a
        # single-writer and covered by the unique constraint).
        tournament = await self._lock_tournament(tournament_id)
        entries = await self.roster_entries(tournament_id)
        minimum = _MIN_ENTRANTS[tournament.mode.value]
        if len(entries) < minimum:
            raise TournamentConflict(
                f"{tournament.mode.value} needs at least {minimum} entrants, got {len(entries)}"
            )
        roster = [
            {
                "entrant_id": entry["entrant_id"],
                "label": entry["label"],
                "package_sha256": entry["package_sha256"],
            }
            for entry in entries
        ]
        snapshot = roster_snapshot(
            tournament.mode, tournament.distributions, tournament.execution_class, roster
        )
        digest = sha256_json(snapshot)
        existing = await self._jobs.find_job(JobType.TOURNAMENT, tournament_id, digest)
        if existing is not None:
            if tournament.status == TournamentStatus.DRAFT:
                await self._mark_running(tournament, actor, correlation_id)
            return tournament, existing
        if tournament.status in (TournamentStatus.RUNNING, TournamentStatus.COMPLETED):
            # A job exists for a different snapshot of a started tournament.
            raise SnapshotConflict(tournament_id)
        if tournament.execution_class == ExecutionClass.OFFICIAL:
            # Admission is checked before queueing (and therefore before the
            # holdout is claimed): the sizing evidence and its signed-off
            # protocol tag must be present in the database.
            await self._check_official_admission(tournament, roster)
        self._quotas.check_tournament_cost(
            tournament.mode.value, len(roster), tournament.distributions
        )
        await self._quotas.check_queued_jobs()
        job = await self._jobs.enqueue(
            actor=actor,
            job_type=JobType.TOURNAMENT,
            entity_id=tournament_id,
            snapshot_digest=digest,
            edition_id=tournament.edition_id,
            tournament_id=tournament_id,
        )
        tournament.snapshot_digest = digest
        tournament.roster = roster
        tournament.protocol_digest = OFFICIAL_PROTOCOL_DIGEST
        await self._mark_running(tournament, actor, correlation_id)
        return tournament, job

    async def _check_official_admission(
        self, tournament: Tournament, roster: list[dict[str, str]]
    ) -> None:
        """P10 admission: a **verified** pilot of these models, official tag.

        The tournament must name a ``sizing_reference`` that is the
        ``results_digest`` of a stored, numerically verified development report
        of the same edition, produced with the frozen official protocol, over
        exactly this ordered roster. Adequate sizing remains the human gate of
        ADR-0012; the arena only refuses to claim a holdout without the
        evidence it was sized on.

        The frozen protocol **digest** (which contract) is a different fact
        from its **freeze provenance** (the signed-off tag/commit and when it
        happened): admission also requires the recorded freeze and that the
        pilot and tournament did not predate it (ADR-0012 chronology).
        """
        reference = (tournament.sizing_reference or "").strip()
        if not reference:
            raise AdmissionRefused(
                "an official tournament needs the approved pilot sizing reference"
            )
        freeze = await require_official_freeze(self._session)
        candidates = await self._session.execute(
            select(Report).where(Report.results_digest == reference)
        )
        hashes = [entry["package_sha256"] for entry in roster]
        for report in candidates.scalars():
            pilot = await self._session.get(Tournament, report.tournament_id)
            if pilot is None or pilot.edition_id != tournament.edition_id:
                continue
            if pilot.execution_class != ExecutionClass.DEVELOPMENT:
                continue
            payload = dict(report.payload)
            if payload.get("protocol_digest") != OFFICIAL_PROTOCOL_DIGEST:
                continue
            verification = dict(report.verification)
            if verification.get("numerical") != "recomputed":
                continue
            pilot_entrants = payload.get("entrants")
            if not isinstance(pilot_entrants, list):
                continue
            pilot_hashes = [item.get("sha256") for item in pilot_entrants]
            if pilot_hashes != hashes:
                continue
            if (pilot.mode.value if hasattr(pilot.mode, "value") else pilot.mode) != (
                tournament.mode.value
            ):
                continue
            check_freeze_chronology(
                freeze,
                pilot_created_at=pilot.created_at,
                tournament_created_at=tournament.created_at,
            )
            return
        raise AdmissionRefused(
            "sizing reference "
            f"{reference[:12]}… is not a verified development report of these "
            "models in this edition under the frozen official protocol"
        )

    async def complete(
        self,
        *,
        actor: Actor,
        tournament: Tournament,
        job: Job,
        report_payload: dict[str, Any],
        verification: dict[str, Any],
    ) -> Report:
        """Persist the verified report and complete the tournament atomically."""
        existing = await self.get_report(tournament.id)
        if existing is not None:
            return existing
        report = Report(
            id=str(uuid.uuid4()),
            tournament_id=tournament.id,
            job_id=job.id,
            mode=report_payload["mode"],
            results_digest=report_payload["results_digest"],
            certified=bool(verification.get("certified", False)),
            payload=report_payload,
            verification=verification,
        )
        self._session.add(report)
        tournament.status = TournamentStatus.COMPLETED
        tournament.completed_at = await db_clock(self._session)
        tournament.failure_reason = None
        await self._session.flush()
        await self._audit.record(
            actor=actor,
            action="tournament.report_persisted",
            resource_type="tournament",
            resource_id=tournament.id,
            edition_id=tournament.edition_id,
            detail={
                "results_digest": report.results_digest,
                "certified": report.certified,
                "job_id": job.id,
            },
        )
        return report

    async def fail(
        self,
        *,
        actor: Actor,
        tournament: Tournament,
        reason: str,
    ) -> Tournament:
        tournament.status = TournamentStatus.FAILED
        tournament.failure_reason = reason
        await self._session.flush()
        await self._audit.record(
            actor=actor,
            action="tournament.failed",
            resource_type="tournament",
            resource_id=tournament.id,
            edition_id=tournament.edition_id,
            outcome="failure",
            detail={"reason": reason},
        )
        return tournament

    async def cancel(self, *, actor: Actor, tournament_id: str) -> Tournament:
        tournament = await self.get_tournament(tournament_id)
        if tournament.status == TournamentStatus.COMPLETED:
            raise TournamentConflict("a completed tournament cannot be cancelled")
        tournament.status = TournamentStatus.CANCELLED
        tournament.completed_at = await db_clock(self._session)
        await self._session.flush()
        await self._audit.record(
            actor=actor,
            action="tournament.cancel",
            resource_type="tournament",
            resource_id=tournament_id,
            edition_id=tournament.edition_id,
        )
        return tournament

    async def get_tournament(self, tournament_id: str) -> Tournament:
        result = await self._session.execute(
            select(Tournament).where(Tournament.id == tournament_id)
        )
        tournament = result.scalar_one_or_none()
        if tournament is None:
            raise TournamentNotFound(tournament_id)
        return tournament

    async def list_tournaments(
        self,
        *,
        edition_id: str | None = None,
        status: TournamentStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Tournament], int]:
        query = select(Tournament).order_by(Tournament.created_at, Tournament.id)
        count_query = select(func.count(Tournament.id))
        if edition_id is not None:
            query = query.where(Tournament.edition_id == edition_id)
            count_query = count_query.where(Tournament.edition_id == edition_id)
        if status is not None:
            query = query.where(Tournament.status == status)
            count_query = count_query.where(Tournament.status == status)
        items = list((await self._session.execute(query.limit(limit).offset(offset))).scalars())
        total = int((await self._session.execute(count_query)).scalar_one())
        return items, total

    async def roster_entries(self, tournament_id: str) -> list[dict[str, str]]:
        """The ordered roster (enrollment position), with label and hash."""
        result = await self._session.execute(
            select(Entrant.id, Entrant.label, Entrant.package_sha256)
            .join(Enrollment, Enrollment.entrant_id == Entrant.id)
            .where(Enrollment.tournament_id == tournament_id)
            .order_by(Enrollment.position, Enrollment.entrant_id)
        )
        return [
            {
                "entrant_id": row.id,
                "label": row.label,
                "package_sha256": row.package_sha256,
            }
            for row in result
        ]

    async def get_report(self, tournament_id: str) -> Report | None:
        result = await self._session.execute(
            select(Report).where(Report.tournament_id == tournament_id)
        )
        return result.scalar_one_or_none()

    async def require_report(self, tournament_id: str) -> Report:
        report = await self.get_report(tournament_id)
        if report is None:
            raise ResultsUnavailable(tournament_id)
        return report

    async def _mark_running(
        self, tournament: Tournament, actor: Actor, correlation_id: str | None
    ) -> None:
        """DRAFT → RUNNING exactly once, even with concurrent starts.

        A conditional UPDATE decides the transition: only the caller whose
        UPDATE matched writes ``started_at`` and the audit event, so a lost
        race (the same snapshot started twice) leaves exactly one
        ``tournament.start`` record.
        """
        if tournament.status != TournamentStatus.DRAFT:
            return
        now = await db_clock(self._session)
        result = await self._session.execute(
            update(Tournament)
            .where(
                Tournament.id == tournament.id,
                Tournament.status == TournamentStatus.DRAFT,
            )
            .values(status=TournamentStatus.RUNNING, started_at=now)
            .execution_options(synchronize_session=False)
            .returning(Tournament.id)
        )
        if result.first() is None:
            await self._session.refresh(tournament)
            return
        await self._session.refresh(tournament)
        await self._audit.record(
            actor=actor,
            action="tournament.start",
            resource_type="tournament",
            resource_id=tournament.id,
            edition_id=tournament.edition_id,
            correlation_id=correlation_id,
            detail={
                "snapshot_digest": tournament.snapshot_digest,
                "mode": tournament.mode.value,
                "distributions": tournament.distributions,
            },
        )

    async def _lock_tournament(self, tournament_id: str) -> Tournament:
        result = await self._session.execute(
            select(Tournament).where(Tournament.id == tournament_id).with_for_update()
        )
        tournament = result.scalar_one_or_none()
        if tournament is None:
            raise TournamentNotFound(tournament_id)
        return tournament


__all__ = ["TournamentService", "roster_snapshot"]
