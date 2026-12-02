"""SQLAlchemy ORM models for the Arena (ADR-0013).

Entities:
- Entrant: uploaded model package with validation status
- Tournament: competition definition with entrants and settings
- Job: execution task assigned to isolated runners
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import BYTEA, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


# --- Enums ---


class EntrantStatus(str, enum.Enum):
    """Entrant lifecycle states."""

    PENDING = "pending"
    VALIDATING = "validating"
    ACTIVE = "active"
    REJECTED = "rejected"
    DISABLED = "disabled"


class TournamentStatus(str, enum.Enum):
    """Tournament lifecycle states."""

    DRAFT = "draft"
    OPEN = "open"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class JobStatus(str, enum.Enum):
    """Job execution states."""

    PENDING = "pending"
    CLAIMED = "claimed"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


# --- Helper ---


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Models ---


class Entrant(Base):
    """A submitted model package awaiting validation or race."""

    __tablename__ = "entrants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    package_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    package_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    package_filename: Mapped[str] = mapped_column(String(255), nullable=False)

    status: Mapped[EntrantStatus] = mapped_column(
        Enum(EntrantStatus, values_callable=lambda e: [x.value for x in e]),
        default=EntrantStatus.PENDING,
    )
    package_name: Mapped[str] = mapped_column(String(64), nullable=True)
    input_dim: Mapped[int] = mapped_column(Integer, nullable=True)
    output_rank: Mapped[int] = mapped_column(SmallInteger, nullable=True)
    opset: Mapped[int] = mapped_column(SmallInteger, nullable=True)
    decision_ms: Mapped[int] = mapped_column(Integer, nullable=True)
    memory_mib: Mapped[int] = mapped_column(Integer, nullable=True)

    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    tournaments: Mapped[list["TournamentEntrant"]] = relationship(
        back_populates="entrant", cascade="all, delete-orphan"
    )
    jobs: Mapped[list["Job"]] = relationship(
        back_populates="entrant", cascade="all, delete-orphan",
        foreign_keys="[Job.entrant_id]"
    )
    ledger_entries: Mapped[list["HoldoutLedgerEntry"]] = relationship(
        back_populates="entrant", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_entrants_user_id_status", "user_id", "status"),
    )


class Tournament(Base):
    """A tournament: a competition between entrants."""

    __tablename__ = "tournaments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    status: Mapped[TournamentStatus] = mapped_column(
        Enum(TournamentStatus, values_callable=lambda e: [x.value for x in e]),
        default=TournamentStatus.DRAFT,
    )

    # Tournament settings
    max_rounds: Mapped[int] = mapped_column(Integer, default=10)
    min_rounds: Mapped[int] = mapped_column(Integer, default=3)
    max_candidates_per_round: Mapped[int] = mapped_column(Integer, default=100)
    use_holdout: Mapped[bool] = mapped_column(Boolean, default=True)
    strict_isolation: Mapped[bool] = mapped_column(Boolean, default=True)

    # Results
    winner_entrant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    total_rounds_played: Mapped[int] = mapped_column(Integer, default=0)
    total_jobs: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    entrants: Mapped[list["TournamentEntrant"]] = relationship(
        back_populates="tournament", cascade="all, delete-orphan"
    )
    jobs: Mapped[list["Job"]] = relationship(
        back_populates="tournament", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_tournaments_user_id_status", "user_id", "status"),
    )


class TournamentEntrant(Base):
    """Many-to-many between tournaments and entrants."""

    __tablename__ = "tournament_entrants"

    tournament_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tournaments.id", ondelete="CASCADE"), primary_key=True
    )
    entrant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("entrants.id", ondelete="CASCADE"), primary_key=True
    )

    # Per-entrant results for this tournament
    wins: Mapped[int] = mapped_column(Integer, default=0)
    losses: Mapped[int] = mapped_column(Integer, default=0)
    draws: Mapped[int] = mapped_column(Integer, default=0)
    total_score: Mapped[float] = mapped_column(Float, default=0.0)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Relationships
    tournament: Mapped["Tournament"] = relationship(back_populates="entrants")
    entrant: Mapped["Entrant"] = relationship(back_populates="tournaments")

    __table_args__ = (
        Index("ix_tournament_entrants_rank", "rank"),
    )


class Job(Base):
    """A single match execution task."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tournament_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entrant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("entrants.id", ondelete="CASCADE"), nullable=False
    )
    opponent_entrant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("entrants.id", ondelete="SET NULL"), nullable=True
    )

    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, values_callable=lambda e: [x.value for x in e]),
        default=JobStatus.PENDING,
    )

    round_number: Mapped[int] = mapped_column(Integer, default=1)
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Lease for distributed workers
    worker_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Results
    score_entrant: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_opponent: Mapped[float | None] = mapped_column(Float, nullable=True)
    decision_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    memory_used_mib: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Finalizer token (prevents race conditions on completion)
    finalizer_token: Mapped[str] = mapped_column(String(36), default=_uuid)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    # Relationships
    tournament: Mapped["Tournament"] = relationship(back_populates="jobs")
    entrant: Mapped["Entrant"] = relationship(
        back_populates="jobs", foreign_keys="[Job.entrant_id]"
    )

    __table_args__ = (
        Index("ix_jobs_tournament_status", "tournament_id", "status"),
        Index("ix_jobs_status_worker", "status", "worker_id"),
        Index("ix_jobs_lease_expires", "lease_expires_at"),
    )


class HoldoutLedgerEntry(Base):
    """Immutable ledger entry for official bench results (ADR-0012)."""

    __tablename__ = "holdout_ledger"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    entrant_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("entrants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Match data
    opponent_entrant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    round_number: Mapped[int] = mapped_column(Integer, default=1)
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Results
    score: Mapped[float] = mapped_column(Float, default=0.0)
    opponent_score: Mapped[float] = mapped_column(Float, default=0.0)
    decision_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    memory_used_mib: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Integrity
    hash_chain: Mapped[str] = mapped_column(String(64), nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    # Metadata
    metadata_: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    # Relationships
    entrant: Mapped["Entrant"] = relationship(back_populates="ledger_entries")

    __table_args__ = (
        UniqueConstraint("entrant_id", "round_number", "seed", name="uq_ledger_entrant_round_seed"),
    )
