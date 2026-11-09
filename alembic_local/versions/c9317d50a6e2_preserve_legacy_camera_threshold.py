"""Preserve the nullable Legacy camera threshold in Local.

Revision ID: c9317d50a6e2
Revises: 47edb328c859
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c9317d50a6e2"
down_revision: Union[str, None] = "47edb328c859"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "cameras",
        sa.Column("crowd_density_threshold", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("cameras", "crowd_density_threshold")
