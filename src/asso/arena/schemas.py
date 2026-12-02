"""Pydantic schemas for API request/response validation (ADR-0013)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

# --- Entrant schemas ---


class EntrantCreate(BaseModel):
    """Request body for uploading a new entrant (model package)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    package_filename: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Original filename of the .asso package",
    )

    @field_validator("package_filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        if not value.endswith(".asso"):
            raise ValueError("package filename must end with .asso")
        if not re.match(r"^[A-Za-z0-9._-]+$", value):
            raise ValueError(
                "package filename contains invalid characters "
                "(only A-Za-z0-9._- allowed)"
            )
        return value


class EntrantResponse(BaseModel):
    """Response for entrant information."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    package_sha256: str
    package_size_bytes: int
    package_filename: str
    status: str
    package_name: str | None = None
    input_dim: int | None = None
    output_rank: int | None = None
    opset: int | None = None
    decision_ms: int | None = None
    memory_mib: int | None = None
    rejection_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    validated_at: datetime | None = None


# --- Tournament schemas ---


class TournamentCreate(BaseModel):
    """Request body for creating a new tournament."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=1, max_length=128)]
    description: str | None = None
    max_rounds: Annotated[int, Field(ge=1, le=100, default=10)]
    min_rounds: Annotated[int, Field(ge=1, le=100, default=3)]
    max_candidates_per_round: Annotated[int, Field(ge=1, le=1000, default=100)]
    use_holdout: bool = True
    strict_isolation: bool = True

    @field_validator("min_rounds")
    @classmethod
    def validate_rounds(cls, v: int, info) -> int:
        if hasattr(info, "data") and isinstance(info.data, dict):
            max_rounds = info.data.get("max_rounds", 10)
            if v > max_rounds:
                raise ValueError("min_rounds must be <= max_rounds")
        return v


class TournamentResponse(BaseModel):
    """Response for tournament information."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None = None
    user_id: str
    status: str
    max_rounds: int
    min_rounds: int
    max_candidates_per_round: int
    use_holdout: bool
    strict_isolation: bool
    winner_entrant_id: str | None = None
    total_rounds_played: int
    total_jobs: int
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class TournamentEntrantResponse(BaseModel):
    """Response for an entrant in a tournament."""

    model_config = ConfigDict(from_attributes=True)

    entrant_id: str
    entrant_name: str | None = None
    wins: int
    losses: int
    draws: int
    total_score: float
    rank: int | None = None


class TournamentDetailResponse(TournamentResponse):
    """Full tournament response including entrants."""

    entrants: list[TournamentEntrantResponse] = []


class TournamentEntrantAdd(BaseModel):
    """Request body for adding an entrant to a tournament."""

    entrant_id: str = Field(..., min_length=1, max_length=36)


# --- Job schemas ---


class JobClaimResponse(BaseModel):
    """Response when a worker claims a job."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    tournament_id: str
    entrant_id: str
    opponent_entrant_id: str | None = None
    round_number: int
    seed: int | None = None
    worker_id: str
    finalizer_token: str
    claimed_at: datetime


class JobFinalizeRequest(BaseModel):
    """Request body for finalizing a job with results."""

    score_entrant: float
    score_opponent: float
    decision_time_ms: float | None = None
    memory_used_mib: int | None = None
    error_message: str | None = None


class JobResponse(BaseModel):
    """Response for job information."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    tournament_id: str
    entrant_id: str
    opponent_entrant_id: str | None = None
    status: str
    round_number: int
    seed: int | None = None
    worker_id: str | None = None
    claimed_at: datetime | None = None
    score_entrant: float | None = None
    score_opponent: float | None = None
    decision_time_ms: float | None = None
    memory_used_mib: int | None = None
    error_message: str | None = None
    finalizer_token: str
    created_at: datetime


# --- Leaderboard schemas ---


class LeaderboardEntry(BaseModel):
    """Single entry in the tournament leaderboard."""

    rank: int
    entrant_id: str
    entrant_name: str | None = None
    wins: int
    losses: int
    draws: int
    total_score: float
    win_rate: float = 0.0


# --- Error schemas ---


class ErrorResponse(BaseModel):
    """Standard error response envelope."""

    error: dict[str, str] = Field(
        ...,
        description="Error envelope with 'code' and 'message' keys",
    )


# --- Pagination schemas ---


class PaginatedResponse(BaseModel):
    """Generic paginated response wrapper."""

    items: list[Any]
    total: int
    page: int
    page_size: int
    total_pages: int
