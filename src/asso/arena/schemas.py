"""Pydantic schemas for the arena API (PRD §5, P11 step §4).

Responses never expose secrets: no lease tokens, no package bytes, no
seeds, no raw worker logs. Entrant uploads answer 202 with the initial
state and a reference to follow.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# --- Entrants ---


class EntrantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    edition_id: str
    label: str
    status: str
    package_sha256: str
    package_size_bytes: int
    manifest_name: str | None = None
    input_dim: int | None = None
    output_rank: int | None = None
    opset: int | None = None
    rejection_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    validated_at: datetime | None = None


class EntrantsPage(BaseModel):
    items: list[EntrantResponse]
    total: int
    limit: int
    offset: int


# --- Tournaments ---


class TournamentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    mode: str = Field(pattern="^(clone|mixed)$")
    distributions: int = Field(ge=1)
    execution_class: str = Field(default="development", pattern="^(development|official)$")
    edition_id: str = Field(min_length=1)
    sizing_reference: str | None = Field(default=None, min_length=64, max_length=64)


class TournamentEnroll(BaseModel):
    entrant_id: str = Field(min_length=1)


class RosterEntryOut(BaseModel):
    entrant_id: str
    label: str
    package_sha256: str


class TournamentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    edition_id: str
    name: str
    description: str | None = None
    status: str
    mode: str
    distributions: int
    execution_class: str
    sizing_reference: str | None = None
    snapshot_digest: str | None = None
    roster: list[RosterEntryOut] = Field(default_factory=list)
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    failure_reason: str | None = None


class TournamentStartResponse(BaseModel):
    tournament: TournamentResponse
    job_id: str
    job_status: str


class LeaderboardEntryOut(BaseModel):
    rank: int
    entrant: str
    entrant_id: str | None = None
    rating: float
    rating_ci: list[float]
    mean_diff_per_hand: float | None = None


class LeaderboardResponse(BaseModel):
    tournament_id: str
    mode: str
    certified: bool
    leaderboard: list[LeaderboardEntryOut]


class VerificationResponse(BaseModel):
    verification: dict[str, Any]


class ResultsResponse(BaseModel):
    tournament_id: str
    status: str
    mode: str
    certified: bool
    results_digest: str
    results: dict[str, Any]
    verification: dict[str, Any]


class TournamentsPage(BaseModel):
    items: list[TournamentResponse]
    total: int
    limit: int
    offset: int


# --- Replay (P12: completed development plays only) ---


class PlaySummaryOut(BaseModel):
    index: int
    distribution: int
    rotation: int
    swap: int
    seats: list[str]
    points: list[int] | None = None
    forfeit: dict[str, Any] | None = None


class PlaysPage(BaseModel):
    tournament_id: str
    items: list[PlaySummaryOut]
    total: int
    limit: int
    offset: int


class ReplayFrameOut(BaseModel):
    move: int
    position: int | None = None
    card: str | None = None
    capture: list[str]
    scopa: bool
    table: list[str]
    hands: dict[str, list[str]]
    piles: dict[str, int]
    scope: dict[str, int]
    turn: int | None = None


class ReplayResponse(BaseModel):
    replay_version: str
    tournament_id: str
    play: PlaySummaryOut
    dealer: int
    frames: list[ReplayFrameOut]
    score: dict[str, Any] | None = None


# --- Principal ---


class MeResponse(BaseModel):
    """The authenticated principal as the UI needs it (never the token)."""

    id: str
    label: str
    role: str
    edition_id: str | None = None


# --- Jobs ---


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_type: str
    entity_id: str
    snapshot_digest: str
    status: str
    tournament_id: str | None = None
    worker_id: str | None = None
    attempts: int
    last_error: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class JobsPage(BaseModel):
    items: list[JobResponse]
    total: int
    limit: int
    offset: int


# --- Audit ---


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    at: datetime
    actor: str
    action: str
    resource_type: str
    resource_id: str
    edition_id: str | None = None
    outcome: str
    correlation_id: str | None = None
    detail: dict[str, Any] | None = None


class AuditPage(BaseModel):
    items: list[AuditEventResponse]
    total: int
    limit: int
    offset: int


# --- Errors / health ---


class ErrorEnvelope(BaseModel):
    error: dict[str, str]


class HealthResponse(BaseModel):
    status: str
    version: str


__all__ = [
    "AuditEventResponse",
    "AuditPage",
    "EntrantResponse",
    "EntrantsPage",
    "ErrorEnvelope",
    "HealthResponse",
    "JobResponse",
    "JobsPage",
    "LeaderboardEntryOut",
    "LeaderboardResponse",
    "MeResponse",
    "PlaySummaryOut",
    "PlaysPage",
    "ReplayFrameOut",
    "ReplayResponse",
    "ResultsResponse",
    "RosterEntryOut",
    "TournamentCreate",
    "TournamentEnroll",
    "TournamentResponse",
    "TournamentStartResponse",
    "TournamentsPage",
    "VerificationResponse",
]
