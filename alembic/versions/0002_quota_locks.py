"""shared quota lock row

Revision ID: 0002_quota_locks
Revises: 0001_arena_schema
Create Date: 2026-12-02 13:10:00.000000

Review follow-up (P11 recheck): shared quotas are a read-then-write decision,
so concurrent requests could both pass the check. The ``quota_locks`` row is
updated at the start of every shared quota check, which takes a row lock on
PostgreSQL and the write lock on SQLite and serializes the checks until the
transaction commits.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers
revision: str = "0002_quota_locks"
down_revision: str | Sequence[str] | None = "0001_arena_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "quota_locks",
        sa.Column("key", sa.String(length=64), primary_key=True),
        sa.Column("seq", sa.Integer(), nullable=False),
    )
    op.execute("INSERT INTO quota_locks (key, seq) VALUES ('shared', 0)")


def downgrade() -> None:
    op.drop_table("quota_locks")
