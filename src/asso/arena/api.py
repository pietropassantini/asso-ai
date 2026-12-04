"""FastAPI routes for the arena backend (P11 step §4 contract).

Every route requires a provisioned bearer credential (fail closed, ADR-0013)
with role and edition checks in the service layer. Worker claim and
finalization are internal to the runner: no public job-mutation endpoints,
and responses never expose lease tokens, package bytes, seeds or raw logs.

Uploads are limited **before multipart parsing** (Content-Length check plus
parser part caps) and the archive bytes are counted in streaming while
hashing, so no-Content-Length requests cannot exceed the canonical limits.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from .audit import AuditService
from .auth import Actor, AuthService
from .config import ArenaConfig
from .entrant_service import EntrantService
from .errors import (
    ArenaError,
    AuthenticationRequired,
    EditionNotFound,
    EntrantNotFound,
    ReplayUnavailable,
    ResultsUnavailable,
    TournamentNotFound,
    arena_error_body,
    status_for_error,
)
from .job_service import JobService
from .models import (
    Edition,
    EntrantStatus,
    ExecutionClass,
    JobStatus,
    JobType,
    Role,
    TournamentMode,
    TournamentStatus,
)
from .multipart_stream import read_archive_upload
from .quota import RateLimiter
from .replay import build_replay, list_plays
from .schemas import (
    AuditEventResponse,
    AuditPage,
    EntrantResponse,
    EntrantsPage,
    HealthResponse,
    JobResponse,
    JobsPage,
    LeaderboardEntryOut,
    LeaderboardResponse,
    MeResponse,
    PlaysPage,
    PlaySummaryOut,
    ReplayResponse,
    ResultsResponse,
    RosterEntryOut,
    TournamentCreate,
    TournamentEnroll,
    TournamentResponse,
    TournamentsPage,
    TournamentStartResponse,
)
from .tournament_service import TournamentService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["arena"])


# --- Dependencies -----------------------------------------------------------


def get_config(request: Request) -> ArenaConfig:
    config: ArenaConfig = request.app.state.config
    return config


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Transaction-scoped session: commit on success, rollback on error."""
    factory = request.app.state.session_factory
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except ArenaError:
            await session.rollback()
            raise
        except Exception:
            await session.rollback()
            raise


async def get_actor(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    config: Annotated[ArenaConfig, Depends(get_config)],
) -> Actor:
    """Authenticate the bearer credential (fail closed) and rate-limit."""
    auth = AuthService(session)
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        logger.info("auth refusal: missing bearer header (%s %s)", request.method, request.url.path)
        raise AuthenticationRequired()
    token = header[7:].strip()
    actor = await auth.authenticate(token)
    limiter: RateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is not None:
        await limiter.check(actor.id)
    return actor


def require(*roles: Role) -> Any:
    """Role gate applied before the endpoint body runs."""

    async def _dependency(actor: Annotated[Actor, Depends(get_actor)]) -> Actor:
        AuthService.require_role(actor, *roles)
        return actor

    return Depends(_dependency)


AdminActor = Annotated[Actor, require(Role.ADMIN)]
CoachActor = Annotated[Actor, require(Role.ADMIN, Role.COACH)]
AnyActor = Annotated[Actor, require(Role.ADMIN, Role.COACH, Role.STUDENT)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
ConfigDep = Annotated[ArenaConfig, Depends(get_config)]


def _correlation_id(request: Request) -> str | None:
    return request.headers.get("x-request-id") or getattr(request.state, "correlation_id", None)


async def _one_chunk(data: bytes) -> AsyncIterator[bytes]:
    """Re-stream already-bounded archive bytes (the ingest API takes a stream)."""
    yield data


def _visible_tournament_or_404(actor: Actor, tournament: object) -> None:
    """Edition separation reads as 404: another edition's resource is absent."""
    from .errors import AuthorizationDenied

    try:
        AuthService.check_edition_access(actor, getattr(tournament, "edition_id", None))
    except AuthorizationDenied as exc:
        raise TournamentNotFound(getattr(tournament, "id", "?")) from exc


def _visible_entrant_or_404(actor: Actor, entrant: object) -> None:
    from .errors import AuthorizationDenied

    try:
        AuthService.check_edition_access(actor, getattr(entrant, "edition_id", None))
    except AuthorizationDenied as exc:
        raise EntrantNotFound(getattr(entrant, "id", "?")) from exc


# --- Entrant endpoints ------------------------------------------------------


@router.post(
    "/entrants",
    response_model=EntrantResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload one .asso package (admin/coach)",
)
async def upload_entrant(
    request: Request,
    actor: CoachActor,
    session: SessionDep,
    config: ConfigDep,
) -> EntrantResponse:
    """Ingest one archive: bytes, record, validation job and audit atomically.

    The body is read with :func:`read_archive_upload`, which caps the total
    body and the archive part **as the bytes arrive**: a chunked upload
    without ``Content-Length`` can never be buffered past the canonical
    limits, and no temporary file is written.
    """
    upload = await read_archive_upload(
        request,
        max_archive_bytes=config.max_archive_bytes,
        max_body_bytes=config.max_body_bytes,
    )
    edition_id = upload.require("edition_id")
    label = (upload.fields.get("label") or upload.filename or "").strip()

    edition = await session.get(Edition, edition_id)
    if edition is None:
        raise EditionNotFound(edition_id)
    AuthService.check_edition_access(actor, edition_id)

    service = EntrantService(session, config)
    entrant, _created = await service.ingest(
        actor=actor,
        edition_id=edition_id,
        label=label,
        stream=_one_chunk(upload.data),
        correlation_id=_correlation_id(request),
    )
    return _entrant_response(entrant)


@router.get("/entrants", response_model=EntrantsPage, summary="List entrants")
async def list_entrants(
    actor: CoachActor,
    session: SessionDep,
    config: ConfigDep,
    edition_id: Annotated[str, Query()],
    status_filter: Annotated[EntrantStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EntrantsPage:
    edition = await session.get(Edition, edition_id)
    if edition is None:
        raise EditionNotFound(edition_id)
    AuthService.check_edition_access(actor, edition_id)
    service = EntrantService(session, config)
    entrants = await service.list_entrants(
        edition_id=edition_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return EntrantsPage(
        items=[_entrant_response(e) for e in entrants],
        total=len(entrants),
        limit=limit,
        offset=offset,
    )


@router.get("/entrants/{entrant_id}", response_model=EntrantResponse, summary="Get an entrant")
async def get_entrant(
    entrant_id: str,
    actor: CoachActor,
    session: SessionDep,
    config: ConfigDep,
) -> EntrantResponse:
    service = EntrantService(session, config)
    entrant = await service.get_entrant(entrant_id)  # 404 when missing
    _visible_entrant_or_404(actor, entrant)
    return _entrant_response(entrant)


@router.delete(
    "/entrants/{entrant_id}",
    response_model=EntrantResponse,
    summary="Logically archive an entrant (admin)",
)
async def archive_entrant(
    entrant_id: str,
    actor: AdminActor,
    session: SessionDep,
    config: ConfigDep,
) -> EntrantResponse:
    service = EntrantService(session, config)
    entrant = await service.archive(actor=actor, entrant_id=entrant_id)
    return _entrant_response(entrant)


# --- Tournament endpoints ----------------------------------------------------


@router.post(
    "/tournaments",
    response_model=TournamentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a tournament (admin)",
)
async def create_tournament(
    body: TournamentCreate,
    actor: AdminActor,
    session: SessionDep,
    config: ConfigDep,
) -> TournamentResponse:
    edition = await session.get(Edition, body.edition_id)
    if edition is None:
        raise EditionNotFound(body.edition_id)
    service = TournamentService(session, config)
    tournament = await service.create(
        actor=actor,
        edition_id=body.edition_id,
        name=body.name,
        mode=TournamentMode(body.mode),
        distributions=body.distributions,
        execution_class=ExecutionClass(body.execution_class),
        description=body.description,
        sizing_reference=body.sizing_reference,
    )
    return _tournament_response(tournament)


@router.post(
    "/tournaments/{tournament_id}/entrants",
    response_model=TournamentResponse,
    summary="Enroll an entrant (admin/coach of the edition)",
)
async def enroll_entrant(
    tournament_id: str,
    body: TournamentEnroll,
    actor: CoachActor,
    session: SessionDep,
    config: ConfigDep,
) -> TournamentResponse:
    service = TournamentService(session, config)
    tournament = await service.get_tournament(tournament_id)
    _visible_tournament_or_404(actor, tournament)
    if not actor.is_admin():
        entrants = EntrantService(session, config)
        entrant = await entrants.get_entrant(body.entrant_id)
        if entrant.owner_principal_id != actor.id:
            raise EntrantNotFound(body.entrant_id)  # 404: not yours
    tournament = await service.add_entrant(
        actor=actor,
        tournament_id=tournament_id,
        entrant_id=body.entrant_id,
    )
    return _tournament_response(tournament)


@router.post(
    "/tournaments/{tournament_id}/start",
    response_model=TournamentStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Freeze the snapshot and start (idempotent; admin)",
)
async def start_tournament(
    tournament_id: str,
    request: Request,
    actor: AdminActor,
    session: SessionDep,
    config: ConfigDep,
) -> TournamentStartResponse:
    service = TournamentService(session, config)
    tournament, job = await service.start(
        actor=actor,
        tournament_id=tournament_id,
        correlation_id=_correlation_id(request),
    )
    return TournamentStartResponse(
        tournament=_tournament_response(tournament),
        job_id=job.id,
        job_status=job.status.value,
    )


@router.get("/tournaments", response_model=TournamentsPage, summary="List tournaments")
async def list_tournaments(
    actor: AnyActor,
    session: SessionDep,
    config: ConfigDep,
    status_filter: Annotated[TournamentStatus | None, Query(alias="status")] = None,
    edition_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TournamentsPage:
    service = TournamentService(session, config)
    effective_edition = edition_id if actor.is_admin() else actor.edition_id
    tournaments, total = await service.list_tournaments(
        edition_id=effective_edition,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return TournamentsPage(
        items=[_tournament_response(t) for t in tournaments],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/tournaments/{tournament_id}", response_model=TournamentResponse, summary="Get a tournament"
)
async def get_tournament(
    tournament_id: str,
    actor: AnyActor,
    session: SessionDep,
    config: ConfigDep,
) -> TournamentResponse:
    service = TournamentService(session, config)
    tournament = await service.get_tournament(tournament_id)
    _visible_tournament_or_404(actor, tournament)
    return _tournament_response(tournament)


@router.get(
    "/tournaments/{tournament_id}/results",
    response_model=ResultsResponse,
    summary="Published results for authorized users",
)
async def get_results(
    tournament_id: str,
    actor: AnyActor,
    session: SessionDep,
    config: ConfigDep,
) -> ResultsResponse:
    service = TournamentService(session, config)
    tournament = await service.get_tournament(tournament_id)
    _visible_tournament_or_404(actor, tournament)
    if tournament.status != TournamentStatus.COMPLETED:
        raise ResultsUnavailable(tournament_id)
    report = await service.require_report(tournament_id)
    payload: dict[str, object] = dict(report.payload)
    results = payload.get("results")
    if not isinstance(results, dict):  # pragma: no cover - P10 contract
        raise ResultsUnavailable(tournament_id)
    return ResultsResponse(
        tournament_id=tournament_id,
        status=tournament.status.value,
        mode=report.mode,
        certified=report.certified,
        results_digest=report.results_digest,
        results=results,
        verification=dict(report.verification),
    )


@router.get(
    "/tournaments/{tournament_id}/leaderboard",
    response_model=LeaderboardResponse,
    summary="Leaderboard of the tournament's mode",
)
async def get_leaderboard(
    tournament_id: str,
    actor: AnyActor,
    session: SessionDep,
    config: ConfigDep,
) -> LeaderboardResponse:
    service = TournamentService(session, config)
    tournament = await service.get_tournament(tournament_id)
    _visible_tournament_or_404(actor, tournament)
    if tournament.status != TournamentStatus.COMPLETED:
        raise ResultsUnavailable(tournament_id)
    report = await service.require_report(tournament_id)
    payload: dict[str, object] = dict(report.payload)
    results = payload.get("results")
    if not isinstance(results, dict):  # pragma: no cover - P10 contract
        raise ResultsUnavailable(tournament_id)
    raw_board = results.get("leaderboard")
    if not isinstance(raw_board, list):  # pragma: no cover - P10 contract
        raise ResultsUnavailable(tournament_id)
    label_to_id = {entry["label"]: entry["entrant_id"] for entry in (tournament.roster or [])}
    entries = [
        LeaderboardEntryOut(
            rank=int(item["rank"]),
            entrant=str(item["entrant"]),
            entrant_id=label_to_id.get(str(item["entrant"])),
            rating=float(item["rating"]),
            rating_ci=[float(v) for v in item["rating_ci"]],
            mean_diff_per_hand=(
                None
                if item.get("mean_diff_per_hand") is None
                else float(item["mean_diff_per_hand"])
            ),
        )
        for item in raw_board
    ]
    return LeaderboardResponse(
        tournament_id=tournament_id,
        mode=report.mode,
        certified=report.certified,
        leaderboard=entries,
    )


# --- Replay (P12): completed development plays only ---------------------------


async def _completed_report_payload(
    service: TournamentService, actor: Actor, tournament_id: str
) -> dict[str, object]:
    """The persisted report of a completed, visible tournament (CP12).

    A running or queued tournament never yields frames, so no hand is
    revealed while play is in progress.
    """
    tournament = await service.get_tournament(tournament_id)
    _visible_tournament_or_404(actor, tournament)
    if tournament.status != TournamentStatus.COMPLETED:
        raise ReplayUnavailable(tournament_id, "the tournament is not completed")
    report = await service.require_report(tournament_id)
    return dict(report.payload)


@router.get(
    "/tournaments/{tournament_id}/plays",
    response_model=PlaysPage,
    summary="Replayable plays of a completed development tournament",
)
async def list_tournament_plays(
    tournament_id: str,
    actor: AnyActor,
    session: SessionDep,
    config: ConfigDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PlaysPage:
    service = TournamentService(session, config)
    payload = await _completed_report_payload(service, actor, tournament_id)
    items, total = list_plays(tournament_id, payload, limit=limit, offset=offset)
    return PlaysPage(
        tournament_id=tournament_id,
        items=[PlaySummaryOut(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/tournaments/{tournament_id}/plays/{play_index}",
    response_model=ReplayResponse,
    summary="Frame-by-frame replay of one completed play",
)
async def get_tournament_replay(
    tournament_id: str,
    play_index: int,
    actor: AnyActor,
    session: SessionDep,
    config: ConfigDep,
) -> ReplayResponse:
    service = TournamentService(session, config)
    payload = await _completed_report_payload(service, actor, tournament_id)
    return ReplayResponse(**build_replay(tournament_id, payload, play_index))


# --- Principal (P12) --------------------------------------------------------


@router.get("/me", response_model=MeResponse, summary="The authenticated principal")
async def get_me(actor: AnyActor) -> MeResponse:
    return MeResponse(
        id=actor.id, label=actor.label, role=actor.role.value, edition_id=actor.edition_id
    )


# --- Job endpoints (read-only, admin; claim/finalize stay private) ------------


@router.get("/jobs", response_model=JobsPage, summary="List jobs (admin)")
async def list_jobs(
    actor: AdminActor,
    session: SessionDep,
    config: ConfigDep,
    status_filter: Annotated[JobStatus | None, Query(alias="status")] = None,
    job_type: Annotated[JobType | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobsPage:
    service = JobService(session, config)
    jobs, total = await service.list_jobs(
        status=status_filter,
        job_type=job_type,
        limit=limit,
        offset=offset,
    )
    return JobsPage(
        items=[_job_response(j) for j in jobs],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/jobs/{job_id}", response_model=JobResponse, summary="Get a job (admin)")
async def get_job(
    job_id: str,
    actor: AdminActor,
    session: SessionDep,
    config: ConfigDep,
) -> JobResponse:
    service = JobService(session, config)
    job = await service.get_job(job_id)
    return _job_response(job)


# --- Audit endpoint (admin, read-only) ---------------------------------------


@router.get("/audit", response_model=AuditPage, summary="Audit events (admin)")
async def list_audit(
    actor: AdminActor,
    session: SessionDep,
    edition_id: Annotated[str | None, Query()] = None,
    action: Annotated[str | None, Query()] = None,
    resource_type: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditPage:
    service = AuditService(session)
    events, total = await service.list_events(
        edition_id=edition_id,
        action=action,
        resource_type=resource_type,
        limit=limit,
        offset=offset,
    )
    return AuditPage(
        items=[
            AuditEventResponse(
                id=e.id,
                at=e.at,
                actor=e.actor,
                action=e.action,
                resource_type=e.resource_type,
                resource_id=e.resource_id,
                edition_id=e.edition_id,
                outcome=e.outcome,
                correlation_id=e.correlation_id,
                detail=None if e.detail is None else dict(e.detail),
            )
            for e in events
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


# --- Health -------------------------------------------------------------------


@router.get("/health", response_model=HealthResponse, summary="Service health (no internals)")
async def health(session: SessionDep) -> HealthResponse:
    from sqlalchemy import text

    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        return HealthResponse(status="degraded", version="0.1.0")
    return HealthResponse(status="ok", version="0.1.0")


# --- Helpers -------------------------------------------------------------------


def _entrant_response(entrant: object) -> EntrantResponse:
    return EntrantResponse(
        id=entrant.id,  # type: ignore[attr-defined]
        edition_id=entrant.edition_id,  # type: ignore[attr-defined]
        label=entrant.label,  # type: ignore[attr-defined]
        status=entrant.status.value,  # type: ignore[attr-defined]
        package_sha256=entrant.package_sha256,  # type: ignore[attr-defined]
        package_size_bytes=entrant.package_size_bytes,  # type: ignore[attr-defined]
        manifest_name=entrant.manifest_name,  # type: ignore[attr-defined]
        input_dim=entrant.input_dim,  # type: ignore[attr-defined]
        output_rank=entrant.output_rank,  # type: ignore[attr-defined]
        opset=entrant.opset,  # type: ignore[attr-defined]
        rejection_reason=entrant.rejection_reason,  # type: ignore[attr-defined]
        created_at=entrant.created_at,  # type: ignore[attr-defined]
        updated_at=entrant.updated_at,  # type: ignore[attr-defined]
        validated_at=entrant.validated_at,  # type: ignore[attr-defined]
    )


def _tournament_response(tournament: object) -> TournamentResponse:
    roster = getattr(tournament, "roster", None) or []
    return TournamentResponse(
        id=tournament.id,  # type: ignore[attr-defined]
        edition_id=tournament.edition_id,  # type: ignore[attr-defined]
        name=tournament.name,  # type: ignore[attr-defined]
        description=tournament.description,  # type: ignore[attr-defined]
        status=tournament.status.value,  # type: ignore[attr-defined]
        mode=tournament.mode.value,  # type: ignore[attr-defined]
        distributions=tournament.distributions,  # type: ignore[attr-defined]
        execution_class=tournament.execution_class.value,  # type: ignore[attr-defined]
        sizing_reference=tournament.sizing_reference,  # type: ignore[attr-defined]
        snapshot_digest=tournament.snapshot_digest,  # type: ignore[attr-defined]
        roster=[RosterEntryOut(**entry) for entry in roster],
        created_at=tournament.created_at,  # type: ignore[attr-defined]
        started_at=tournament.started_at,  # type: ignore[attr-defined]
        completed_at=tournament.completed_at,  # type: ignore[attr-defined]
        failure_reason=tournament.failure_reason,  # type: ignore[attr-defined]
    )


def _job_response(job: object) -> JobResponse:
    return JobResponse(
        id=job.id,  # type: ignore[attr-defined]
        job_type=job.job_type.value,  # type: ignore[attr-defined]
        entity_id=job.entity_id,  # type: ignore[attr-defined]
        snapshot_digest=job.snapshot_digest,  # type: ignore[attr-defined]
        status=job.status.value,  # type: ignore[attr-defined]
        tournament_id=job.tournament_id,  # type: ignore[attr-defined]
        worker_id=job.worker_id,  # type: ignore[attr-defined]
        attempts=job.attempts,  # type: ignore[attr-defined]
        last_error=job.last_error,  # type: ignore[attr-defined]
        created_at=job.created_at,  # type: ignore[attr-defined]
        completed_at=job.completed_at,  # type: ignore[attr-defined]
    )


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    detail = "; ".join(
        f"{'.'.join(str(p) for p in e.get('loc', []))}: {e.get('msg', 'invalid')}"
        for e in exc.errors()
    )
    logger.info("validation refusal: %s %s %s", request.method, request.url.path, detail)
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "validation_error", "message": detail}},
    )


async def arena_error_handler(request: Request, exc: ArenaError) -> JSONResponse:
    logger.info("arena refusal: %s %s -> %s", request.method, request.url.path, exc.code)
    return JSONResponse(status_code=status_for_error(exc), content=arena_error_body(exc))


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "internal_error", "message": "internal server error"}},
    )


__all__ = [
    "arena_error_handler",
    "get_actor",
    "get_session",
    "router",
    "unhandled_error_handler",
    "validation_error_handler",
]
