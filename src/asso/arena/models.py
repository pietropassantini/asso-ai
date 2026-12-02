"""ORM models for the Arena (ADR-0013).

Tables: editions, principals, entrants (original package bytes in BYTEA),
tournaments (frozen ordered roster snapshots), jobs (one job per validation
or whole tournament, unique on type+entity+snapshot), reports (the full P10
report), ledger anchors (per official edition), protocol freezes (the
recorded ADR-0012 tag/commit provenance an official tournament must quote)
and the append-only audit log.

Portable column types are used so the same models serve PostgreSQL
(production) and SQLite (unit tests): ``LargeBinary`` maps to PostgreSQL
``BYTEA`` and ``JSON`` to ``JSONB``-equivalent storage semantics.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base, utcnow


def _uuid() -> str:
    return str(uuid.uuid4())


class Role(enum.StrEnum):
    """ADR-0013 roles: global admin, edition-scoped coach, edition student."""

    ADMIN = "admin"
    COACH = "coach"
    STUDENT = "student"


class EditionStatus(enum.StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"


class EntrantStatus(enum.StrEnum):
    PENDING_VALIDATION = "pending_validation"
    ACTIVE = "active"
    REJECTED = "rejected"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class TournamentMode(enum.StrEnum):
    CLONE = "clone"
    MIXED = "mixed"


class ExecutionClass(enum.StrEnum):
    DEVELOPMENT = "development"
    OFFICIAL = "official"


class TournamentStatus(enum.StrEnum):
    DRAFT = "draft"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobType(enum.StrEnum):
    VALIDATION = "validation"
    TOURNAMENT = "tournament"


class JobStatus(enum.StrEnum):
    PENDING = "pending"
    CLAIMED = "claimed"
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    CANCELLED = "cancelled"


class Edition(Base):
    __tablename__ = "editions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    status: Mapped[EditionStatus] = mapped_column(
        Enum(EditionStatus, values_callable=lambda e: [x.value for x in e]),
        default=EditionStatus.ACTIVE,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    principals: Mapped[list[Principal]] = relationship(back_populates="edition")
    entrants: Mapped[list[Entrant]] = relationship(back_populates="edition")
    tournaments: Mapped[list[Tournament]] = relationship(back_populates="edition")
    ledger_anchor: Mapped[LedgerAnchor | None] = relationship(
        back_populates="edition", uselist=False
    )


class Principal(Base):
    """A provisioned identity (ADR-0013): only the token verifier is stored."""

    __tablename__ = "principals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[Role] = mapped_column(
        Enum(Role, values_callable=lambda e: [x.value for x in e]),
        nullable=False,
    )
    edition_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("editions.id"), nullable=True, index=True
    )
    token_verifier: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    edition: Mapped[Edition | None] = relationship(back_populates="principals")

    __table_args__ = (Index("ix_principals_role_edition", "role", "edition_id"),)


class Entrant(Base):
    """An uploaded ``.asso`` package with its original bytes and lifecycle."""

    __tablename__ = "entrants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    edition_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("editions.id"), nullable=False, index=True
    )
    owner_principal_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(128), nullable=False)

    package_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    package_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    package_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)

    status: Mapped[EntrantStatus] = mapped_column(
        Enum(EntrantStatus, values_callable=lambda e: [x.value for x in e]),
        default=EntrantStatus.PENDING_VALIDATION,
    )

    manifest_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    input_dim: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    opset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    edition: Mapped[Edition] = relationship(back_populates="entrants")

    __table_args__ = (
        Index("ix_entrants_edition_status", "edition_id", "status"),
        Index("ix_entrants_owner_status", "owner_principal_id", "status"),
    )


class Tournament(Base):
    """A competition; the roster is frozen into a snapshot at start."""

    __tablename__ = "tournaments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    edition_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("editions.id"), nullable=False, index=True
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    mode: Mapped[TournamentMode] = mapped_column(
        Enum(TournamentMode, values_callable=lambda e: [x.value for x in e]),
        nullable=False,
    )
    distributions: Mapped[int] = mapped_column(Integer, nullable=False)
    execution_class: Mapped[ExecutionClass] = mapped_column(
        Enum(ExecutionClass, values_callable=lambda e: [x.value for x in e]),
        nullable=False,
        default=ExecutionClass.DEVELOPMENT,
    )
    sizing_reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """results_digest of the approved development pilot justifying the size."""

    status: Mapped[TournamentStatus] = mapped_column(
        Enum(TournamentStatus, values_callable=lambda e: [x.value for x in e]),
        default=TournamentStatus.DRAFT,
    )

    # Frozen at start: ordered roster with id, label, archive hash.
    snapshot_digest: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    roster: Mapped[list[dict[str, str]] | None] = mapped_column(JSON, nullable=True)
    protocol_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    edition: Mapped[Edition] = relationship(back_populates="tournaments")
    jobs: Mapped[list[Job]] = relationship(back_populates="tournament")
    report: Mapped[Report | None] = relationship(back_populates="tournament", uselist=False)

    __table_args__ = (Index("ix_tournaments_edition_status", "edition_id", "status"),)


class Enrollment(Base):
    """Ordered roster enrollment (frozen position at start)."""

    __tablename__ = "tournament_enrollments"

    tournament_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tournaments.id", ondelete="CASCADE"),
        primary_key=True,
    )
    entrant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("entrants.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (UniqueConstraint("tournament_id", "position", name="uq_enrollment_position"),)


class Job(Base):
    """One validation or one whole tournament (ADR-0013: job per tournament)."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_type: Mapped[JobType] = mapped_column(
        Enum(JobType, values_callable=lambda e: [x.value for x in e]),
        nullable=False,
    )
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    snapshot_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, values_callable=lambda e: [x.value for x in e]),
        default=JobStatus.PENDING,
    )

    tournament_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tournaments.id"), nullable=True, index=True
    )

    # Lease (DB clock authority, one-time token per attempt).
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    worker_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    tournament: Mapped[Tournament | None] = relationship(back_populates="jobs")

    __table_args__ = (
        UniqueConstraint(
            "job_type",
            "entity_id",
            "snapshot_digest",
            name="uq_jobs_type_entity_snapshot",
        ),
        Index("ix_jobs_status_created", "status", "created_at"),
        Index("ix_jobs_lease_expires", "lease_expires_at"),
    )


class Report(Base):
    """The full P10 report of one tournament, with its verification."""

    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tournament_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tournaments.id"), nullable=False, unique=True, index=True
    )
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("jobs.id"), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    results_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    certified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    verification: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tournament: Mapped[Tournament] = relationship(back_populates="report")


class LedgerAnchor(Base):
    """DB anchor of the P10 holdout ledger head for one official edition."""

    __tablename__ = "ledger_anchors"

    edition_id: Mapped[str] = mapped_column(String(36), ForeignKey("editions.id"), primary_key=True)
    head: Mapped[str] = mapped_column(String(64), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    edition: Mapped[Edition] = relationship(back_populates="ledger_anchor")


class ProtocolFreeze(Base):
    """Recorded ADR-0012 freeze provenance: signed-off tag, commit and digest.

    The protocol digest proves *which* frozen contract a run used; this row
    proves that the human sign-off and its tag predate the official work.
    Official admission requires a row whose ``tag`` and ``protocol_digest``
    match the code and whose ``frozen_at`` precedes both the sizing pilot
    report and the tournament (ADR-0012 freeze-chronology rule).
    """

    __tablename__ = "protocol_freezes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tag: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    protocol_digest: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    approved_by: Mapped[str] = mapped_column(String(128), nullable=False)
    frozen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class QuotaLock(Base):
    """One row per shared-quota key; the UPDATE serializes concurrent checks.

    A quota is a read-then-write decision, so two concurrent requests could
    both pass it. Bumping ``seq`` on this row at the start of the check takes a
    row lock on PostgreSQL and the write lock on SQLite, which serializes the
    checks until the transaction commits. The counter also gives operators an
    observable "quota checks so far" figure.
    """

    __tablename__ = "quota_locks"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


SHARED_QUOTA_KEY = "shared"


class AuditEvent(Base):
    """Append-only, sanitized mutation audit (ADR-0013)."""

    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    resource_id: Mapped[str] = mapped_column(String(64), nullable=False)
    edition_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (Index("ix_audit_edition_at", "edition_id", "at"),)


# Legacy imports kept out: this schema replaces the P11 first draft entirely.


__all__ = [
    "SHARED_QUOTA_KEY",
    "AuditEvent",
    "Edition",
    "EditionStatus",
    "Entrant",
    "EntrantStatus",
    "ExecutionClass",
    "Job",
    "JobStatus",
    "JobType",
    "LedgerAnchor",
    "Principal",
    "ProtocolFreeze",
    "QuotaLock",
    "Report",
    "Role",
    "Tournament",
    "TournamentMode",
    "TournamentStatus",
]
