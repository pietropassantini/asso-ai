"""initial arena schema

Revision ID: 0001_initial
Revises:
Create Date: 2024-01-01 00:00:00.000000
"""
from typing import Sequence, Union

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    event,
    text,
)
from alembic import op
import sqlalchemy as sa

# revision identifiers
revision: str = "0001_initial"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create enums
    op.execute("CREATE TYPE entrant_status AS ENUM ('pending', 'validating', 'active', 'rejected', 'disabled')")
    op.execute("CREATE TYPE tournament_status AS ENUM ('draft', 'open', 'running', 'completed', 'cancelled')")
    op.execute("CREATE TYPE job_status AS ENUM ('pending', 'claimed', 'running', 'completed', 'failed', 'timeout', 'cancelled')")

    # Entrants table
    op.create_table(
        "entrants",
        Column("id", String(36), primary_key=True),
        Column("user_id", String(64), nullable=False, index=True),
        Column("package_sha256", String(64), nullable=False, unique=True),
        Column("package_size_bytes", sa.BigInteger, nullable=False),
        Column("package_filename", String(255), nullable=False),
        Column("status", Enum("pending", "validating", "active", "rejected", "disabled", name="entrant_status"), nullable=False, server_default="pending"),
        Column("package_name", String(64), nullable=True),
        Column("input_dim", Integer, nullable=True),
        Column("output_rank", sa.SmallInteger, nullable=True),
        Column("opset", sa.SmallInteger, nullable=True),
        Column("decision_ms", Integer, nullable=True),
        Column("memory_mib", Integer, nullable=True),
        Column("rejection_reason", Text, nullable=True),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        Column("updated_at", DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        Column("validated_at", DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_entrants_user_id_status", "entrants", ["user_id", "status"])

    # Tournaments table
    op.create_table(
        "tournaments",
        Column("id", String(36), primary_key=True),
        Column("name", String(128), nullable=False),
        Column("description", Text, nullable=True),
        Column("user_id", String(64), nullable=False, index=True),
        Column("status", Enum("draft", "open", "running", "completed", "cancelled", name="tournament_status"), nullable=False, server_default="draft"),
        Column("max_rounds", Integer, nullable=False, server_default="10"),
        Column("min_rounds", Integer, nullable=False, server_default="3"),
        Column("max_candidates_per_round", Integer, nullable=False, server_default="100"),
        Column("use_holdout", Boolean, nullable=False, server_default="true"),
        Column("strict_isolation", Boolean, nullable=False, server_default="true"),
        Column("winner_entrant_id", String(36), nullable=True),
        Column("total_rounds_played", Integer, nullable=False, server_default="0"),
        Column("total_jobs", Integer, nullable=False, server_default="0"),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        Column("updated_at", DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        Column("started_at", DateTime(timezone=True), nullable=True),
        Column("completed_at", DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tournaments_user_id_status", "tournaments", ["user_id", "status"])

    # Tournament entrants (many-to-many)
    op.create_table(
        "tournament_entrants",
        Column("tournament_id", String(36), ForeignKey("tournaments.id", ondelete="CASCADE"), primary_key=True),
        Column("entrant_id", String(36), ForeignKey("entrants.id", ondelete="CASCADE"), primary_key=True),
        Column("wins", Integer, nullable=False, server_default="0"),
        Column("losses", Integer, nullable=False, server_default="0"),
        Column("draws", Integer, nullable=False, server_default="0"),
        Column("total_score", Float, nullable=False, server_default="0.0"),
        Column("rank", Integer, nullable=True),
    )
    op.create_index("ix_tournament_entrants_rank", "tournament_entrants", ["rank"])

    # Jobs table
    op.create_table(
        "jobs",
        Column("id", String(36), primary_key=True),
        Column("tournament_id", String(36), ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False, index=True),
        Column("entrant_id", String(36), ForeignKey("entrants.id", ondelete="CASCADE"), nullable=False),
        Column("opponent_entrant_id", String(36), ForeignKey("entrants.id", ondelete="SET NULL"), nullable=True),
        Column("status", Enum("pending", "claimed", "running", "completed", "failed", "timeout", "cancelled", name="job_status"), nullable=False, server_default="pending"),
        Column("round_number", Integer, nullable=False, server_default="1"),
        Column("seed", Integer, nullable=True),
        Column("worker_id", String(64), nullable=True),
        Column("claimed_at", DateTime(timezone=True), nullable=True),
        Column("lease_expires_at", DateTime(timezone=True), nullable=True),
        Column("score_entrant", Float, nullable=True),
        Column("score_opponent", Float, nullable=True),
        Column("decision_time_ms", Float, nullable=True),
        Column("memory_used_mib", Integer, nullable=True),
        Column("error_message", Text, nullable=True),
        Column("finalizer_token", String(36), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_jobs_tournament_status", "jobs", ["tournament_id", "status"])
    op.create_index("ix_jobs_status_worker", "jobs", ["status", "worker_id"])
    op.create_index("ix_jobs_lease_expires", "jobs", ["lease_expires_at"])

    # Holdout ledger table
    op.create_table(
        "holdout_ledger",
        Column("id", String(36), primary_key=True),
        Column("entrant_id", String(36), ForeignKey("entrants.id", ondelete="CASCADE"), nullable=False, index=True),
        Column("opponent_entrant_id", String(36), nullable=True),
        Column("round_number", Integer, nullable=False, server_default="1"),
        Column("seed", Integer, nullable=True),
        Column("score", Float, nullable=False, server_default="0.0"),
        Column("opponent_score", Float, nullable=False, server_default="0.0"),
        Column("decision_time_ms", Float, nullable=True),
        Column("memory_used_mib", Integer, nullable=True),
        Column("hash_chain", String(64), nullable=False),
        Column("prev_hash", String(64), nullable=False),
        Column("metadata_", sa.dialects.postgresql.JSONB, nullable=False, server_default="{}"),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_unique_constraint("uq_ledger_entrant_round_seed", "holdout_ledger", ["entrant_id", "round_number", "seed"])


def downgrade() -> None:
    op.drop_table("holdout_ledger")
    op.drop_table("jobs")
    op.drop_table("tournament_entrants")
    op.drop_table("tournaments")
    op.drop_table("entrants")
    op.execute("DROP TYPE job_status")
    op.execute("DROP TYPE tournament_status")
    op.execute("DROP TYPE entrant_status")
