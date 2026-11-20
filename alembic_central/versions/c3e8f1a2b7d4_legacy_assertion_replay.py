"""Add persistent Legacy assertion replay protection.

Revision ID: c3e8f1a2b7d4
Revises: 2a7f61c0d3b4
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3e8f1a2b7d4"
down_revision: Union[str, None] = "2a7f61c0d3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "central_legacy_assertion_jtis",
        sa.Column("jti", sa.String(length=200), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "consumed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("jti"),
    )
    op.create_index(
        "ix_central_legacy_assertion_jtis_expires_at",
        "central_legacy_assertion_jtis",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_central_legacy_assertion_jtis_expires_at",
        table_name="central_legacy_assertion_jtis",
    )
    op.drop_table("central_legacy_assertion_jtis")
