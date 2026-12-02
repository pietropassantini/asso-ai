"""${message}

Revision ID: ${revision}
Revises: ${parent_revision | comma, 20}
Create Date: ${create_date}
"""
from typing import Sequence, Union

from sqlalchemy import Column, MetaData, Table, text
from alembic import op
import sqlalchemy as sa

${imports if imports else ""}

# revision identifiers
revision: str = ${repr(down_revision)}
down_revision: Union[str, Sequence[str], None] = ${repr(down_revision)}
branch_labels: Union[str, Sequence[str], None] = ${repr(branch_labels)}
depends_on: Union[str, Sequence[str], None] = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
