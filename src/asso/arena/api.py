"""FastAPI routes for the Arena backend (Increment 4: API & CP11 Closure).

Endpoints:
- Entrant management: upload, list, get, status
- Tournament management: create, list, get, start, cancel
- Job management: claim, finalize, list
- Health and status
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from io import BytesIO
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from fastapi import Request

from .auth import AuthManager, security
from .config import ArenaConfig
from .database import get_session_factory
from .entrant_service import EntrantService
from .errors import ArenaError, status_for_error
from .job_service import JobService
from .models import EntrantStatus, JobStatus, TournamentStatus
from .schemas import (
    EntrantCreate,
    EntrantResponse,
    ErrorResponse,
    JobClaimResponse,
    JobFinalizeRequest,
    JobResponse,
    PaginatedResponse,
    TournamentCreate,
    TournamentDetailResponse,
    TournamentResponse,
    TournamentEntrantAdd,
    TournamentEntrantResponse,
)
from .tournament_service import TournamentService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["arena"])


def _get_config(request: Request) -> ArenaConfig:
    """Get ArenaConfig from FastAPI app state."""
    return request.app.state.config


def _get_auth(config: ArenaConfig) -> AuthManager:
    """Create an AuthManager from config."""
    return AuthManager(config)


def _get_user_id(
    credentials = Depends(security),
    config: ArenaConfig = Depends(_get_config),
) -> str:
    """Extract user_id from bearer token."""
    manager = AuthManager(config)
    # For sync FastAPI, we need to handle async auth differently
    import asyncio
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(
            manager.authenticate(credentials)
        )
    finally:
        loop.close()


def _get_session(session: AsyncSession = Depends(get_session_factory)) -> AsyncSession:
    """Get a database session."""
    return session


# --- Helper functions ---


def _error_response(error: ArenaError) -> JSONResponse:
    """Create an error response."""
    return JSONResponse(
        status_code=status_for_error(error),
        content={"error": {"code": error.code, "message": error.message}},
    )


def _paginated(items: list, total: int, page: int, page_size: int) -> dict:
    """Create a paginated response."""
    total_pages = max(1, (total + page_size - 1) // page_size)
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


# --- Entrant endpoints ---


@router.post(
    "/entrants",
    response_model=EntrantResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
    summary="Upload a new entrant (model package)",
)
async def upload_entrant(
    file: UploadFile = File(..., description="The .asso package file"),
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    user_id: str = Depends(_get_user_id),
    request: Request = Depends(),
) -> EntrantResponse:
    """Upload a new entrant model package.

    The package is validated asynchronously. Check the entrant status
    via GET /entrants/{id} to see when validation completes.
    """
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No filename provided",
        )

    if not file.filename.endswith(".asso"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must be a .asso package",
        )

    # Read file content
    content = await file.read()

    if len(content) > config.max_archive_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_PAYLOAD_TOO_LARGE,
            detail=f"File too large: {len(content)} bytes (max {config.max_archive_bytes})",
        )

    try:
        service = EntrantService(session, config)
        entrant = await service.create_entrant(user_id, file.filename, content)
        return _entrant_to_response(entrant)
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


@router.get(
    "/entrants/{entrant_id}",
    response_model=EntrantResponse,
    responses={404: {"model": ErrorResponse}},
    summary="Get an entrant by ID",
)
async def get_entrant(
    entrant_id: str,
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    request: Request = Depends(),
) -> EntrantResponse:
    """Get entrant details by ID."""
    service = EntrantService(session, config)
    try:
        entrant = await service.get_entrant(entrant_id)
        return _entrant_to_response(entrant)
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


@router.get(
    "/entrants",
    response_model=dict,
    summary="List entrants",
)
async def list_entrants(
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    user_id: str = Depends(_get_user_id),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    request: Request = Depends(),
) -> dict:
    """List entrants with optional filters."""
    service = EntrantService(session, config)

    status_enum = None
    if status_filter:
        try:
            status_enum = EntrantStatus(status_filter)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status: {status_filter}",
            )

    entrants = await service.list_entrants(
        user_id=user_id,
        status=status_enum,
        limit=limit,
        offset=offset,
    )

    total = len(entrants)
    items = [_entrant_to_response(e) for e in entrants]

    return _paginated(items, total, offset, limit)


# --- Tournament endpoints ---


@router.post(
    "/tournaments",
    response_model=TournamentResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Create a new tournament",
)
async def create_tournament(
    body: TournamentCreate,
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    user_id: str = Depends(_get_user_id),
    request: Request = Depends(),
) -> TournamentResponse:
    """Create a new tournament in DRAFT status."""
    try:
        service = TournamentService(session, config)
        tournament = await service.create_tournament(
            name=body.name,
            user_id=user_id,
            description=body.description,
            max_rounds=body.max_rounds,
            min_rounds=body.min_rounds,
            max_candidates_per_round=body.max_candidates_per_round,
            use_holdout=body.use_holdout,
            strict_isolation=body.strict_isolation,
        )
        return _tournament_to_response(tournament)
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


@router.get(
    "/tournaments/{tournament_id}",
    response_model=TournamentDetailResponse,
    responses={404: {"model": ErrorResponse}},
    summary="Get tournament details",
)
async def get_tournament(
    tournament_id: str,
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    request: Request = Depends(),
) -> TournamentDetailResponse:
    """Get tournament details including entrants."""
    service = TournamentService(session, config)
    try:
        tournament = await service.get_tournament(tournament_id)
        entrants = await service.get_tournament_entrants(tournament_id)

        entrant_responses = []
        for te in entrants:
            entrant_responses.append(
                TournamentEntrantResponse(
                    entrant_id=te.entrant_id,
                    wins=te.wins,
                    losses=te.losses,
                    draws=te.draws,
                    total_score=te.total_score,
                    rank=te.rank,
                )
            )

        return TournamentDetailResponse(
            **{k: getattr(tournament, k) for k in TournamentResponse.model_fields},
            entrants=entrant_responses,
        )
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


@router.post(
    "/tournaments/{tournament_id}/start",
    response_model=TournamentResponse,
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Start a tournament",
)
async def start_tournament(
    tournament_id: str,
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    request: Request = Depends(),
) -> TournamentResponse:
    """Start a tournament (transitions from DRAFT to RUNNING)."""
    service = TournamentService(session, config)
    try:
        tournament = await service.start_tournament(tournament_id)
        return _tournament_to_response(tournament)
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


@router.post(
    "/tournaments/{tournament_id}/cancel",
    response_model=TournamentResponse,
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Cancel a tournament",
)
async def cancel_tournament(
    tournament_id: str,
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    request: Request = Depends(),
) -> TournamentResponse:
    """Cancel a tournament."""
    service = TournamentService(session, config)
    try:
        tournament = await service.cancel_tournament(tournament_id)
        return _tournament_to_response(tournament)
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


@router.post(
    "/tournaments/{tournament_id}/entrants",
    response_model=TournamentEntrantResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Add an entrant to a tournament",
)
async def add_tournament_entrant(
    tournament_id: str,
    body: TournamentEntrantAdd,
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    request: Request = Depends(),
) -> TournamentEntrantResponse:
    """Add an entrant to a tournament."""
    service = TournamentService(session, config)
    try:
        te = await service.add_entrant(tournament_id, body.entrant_id)
        return TournamentEntrantResponse(
            entrant_id=te.entrant_id,
            wins=te.wins,
            losses=te.losses,
            draws=te.draws,
            total_score=te.total_score,
            rank=te.rank,
        )
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


# --- Job endpoints ---


@router.post(
    "/jobs/{job_id}/claim",
    response_model=JobClaimResponse,
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Claim a pending job",
)
async def claim_job(
    job_id: str,
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    worker_id: str = Query(..., description="Worker identifier"),
    request: Request = Depends(),
) -> JobClaimResponse:
    """Claim a pending job for execution by a worker."""
    service = JobService(session, config)
    try:
        claim = await service.claim_job(job_id, worker_id)
        return claim
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


@router.post(
    "/jobs/{job_id}/finalize",
    response_model=JobResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Finalize a job with results",
)
async def finalize_job(
    job_id: str,
    body: JobFinalizeRequest,
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    finalizer_token: str = Query(..., description="Finalizer token from claim"),
    request: Request = Depends(),
) -> JobResponse:
    """Finalize a job with match results."""
    service = JobService(session, config)
    try:
        job = await service.finalize_job(job_id, body, finalizer_token)
        return _job_to_response(job)
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


@router.get(
    "/jobs/{job_id}",
    response_model=JobResponse,
    responses={404: {"model": ErrorResponse}},
    summary="Get a job by ID",
)
async def get_job(
    job_id: str,
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    request: Request = Depends(),
) -> JobResponse:
    """Get job details."""
    service = JobService(session, config)
    try:
        job = await service.get_job(job_id)
        return _job_to_response(job)
    except ArenaError as e:
        raise _http_exception_from_arena_error(e)


@router.get(
    "/jobs",
    response_model=dict,
    summary="List jobs",
)
async def list_jobs(
    session: AsyncSession = Depends(_get_session),
    config: ArenaConfig = Depends(_get_config),
    tournament_id: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=500),
    request: Request = Depends(),
) -> dict:
    """List jobs with optional filters."""
    service = JobService(session, config)

    status_enum = None
    if status_filter:
        try:
            status_enum = JobStatus(status_filter)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status: {status_filter}",
            )

    jobs = await service.list_jobs(
        tournament_id=tournament_id,
        status=status_enum,
        limit=limit,
    )

    items = [_job_to_response(j) for j in jobs]
    return {
        "items": items,
        "total": len(items),
        "page": 1,
        "page_size": limit,
        "total_pages": 1,
    }


# --- Health endpoint ---


@router.get("/health", summary="Health check")
async def health_check() -> dict:
    """Health check endpoint."""
    return {
        "status": "ok",
        "version": "0.1.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# --- Helper functions ---


def _entrant_to_response(entrant: "Entrant") -> EntrantResponse:
    """Convert an Entrant model to response schema."""
    return EntrantResponse(
        id=entrant.id,
        user_id=entrant.user_id,
        package_sha256=entrant.package_sha256,
        package_size_bytes=entrant.package_size_bytes,
        package_filename=entrant.package_filename,
        status=entrant.status.value,
        package_name=entrant.package_name,
        input_dim=entrant.input_dim,
        output_rank=entrant.output_rank,
        opset=entrant.opset,
        decision_ms=entrant.decision_ms,
        memory_mib=entrant.memory_mib,
        rejection_reason=entrant.rejection_reason,
        created_at=entrant.created_at,
        updated_at=entrant.updated_at,
        validated_at=entrant.validated_at,
    )


def _tournament_to_response(tournament: "Tournament") -> TournamentResponse:
    """Convert a Tournament model to response schema."""
    return TournamentResponse(
        id=tournament.id,
        name=tournament.name,
        description=tournament.description,
        user_id=tournament.user_id,
        status=tournament.status.value,
        max_rounds=tournament.max_rounds,
        min_rounds=tournament.min_rounds,
        max_candidates_per_round=tournament.max_candidates_per_round,
        use_holdout=tournament.use_holdout,
        strict_isolation=tournament.strict_isolation,
        winner_entrant_id=tournament.winner_entrant_id,
        total_rounds_played=tournament.total_rounds_played,
        total_jobs=tournament.total_jobs,
        created_at=tournament.created_at,
        updated_at=tournament.updated_at,
        started_at=tournament.started_at,
        completed_at=tournament.completed_at,
    )


def _job_to_response(job: "Job") -> JobResponse:
    """Convert a Job model to response schema."""
    return JobResponse(
        id=job.id,
        tournament_id=job.tournament_id,
        entrant_id=job.entrant_id,
        opponent_entrant_id=job.opponent_entrant_id,
        status=job.status.value,
        round_number=job.round_number,
        seed=job.seed,
        worker_id=job.worker_id,
        claimed_at=job.claimed_at,
        score_entrant=job.score_entrant,
        score_opponent=job.score_opponent,
        decision_time_ms=job.decision_time_ms,
        memory_used_mib=job.memory_used_mib,
        error_message=job.error_message,
        finalizer_token=job.finalizer_token,
        created_at=job.created_at,
    )


def _http_exception_from_arena_error(error: ArenaError) -> HTTPException:
    """Convert an ArenaError to an HTTPException."""
    status_code = status_for_error(error)
    return HTTPException(
        status_code=status_code,
        detail={"code": error.code, "message": error.message},
    )
