"""protocol freeze provenance

Revision ID: 0003_protocol_freezes
Revises: 0002_quota_locks
Create Date: 2026-12-02 15:00:00.000000

Review follow-up (P11 recheck of 5218536): the official admission checked the
stored pilot, edition, protocol digest, mode and roster hashes but not the
recorded **freeze provenance** (ADR-0012: signed-off tag and commit), so a
tournament could claim a holdout without the freeze evidence. This table is
the trusted record: tag, commit and digest, plus the ``frozen_at`` timestamp
used for the freeze-chronology check against the sizing pilot.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers
revision: str = "0003_protocol_freezes"
down_revision: str | Sequence[str] | None = "0002_quota_locks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "protocol_freezes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tag", sa.String(length=64), nullable=False),
        sa.Column("commit_sha", sa.String(length=40), nullable=False),
        sa.Column("protocol_digest", sa.String(length=64), nullable=False),
        sa.Column("approved_by", sa.String(length=128), nullable=False),
        sa.Column("frozen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tag"),
    )
    op.create_index(
        "ix_protocol_freezes_protocol_digest",
        "protocol_freezes",
        ["protocol_digest"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_protocol_freezes_protocol_digest", table_name="protocol_freezes")
    op.drop_table("protocol_freezes")
