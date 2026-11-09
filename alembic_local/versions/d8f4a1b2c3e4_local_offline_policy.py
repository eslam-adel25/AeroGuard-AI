"""Persist Local offline-license policy state."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d8f4a1b2c3e4"
down_revision: Union[str, None] = "b4e8c1d2f607"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "local_license_states",
        sa.Column("next_check_due_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.add_column(
        "local_license_states",
        sa.Column("grace_deadline_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.add_column(
        "local_license_states",
        sa.Column("last_central_failure_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.add_column(
        "local_license_states",
        sa.Column(
            "policy_status",
            sa.String(length=32),
            nullable=False,
            server_default="ONLINE_VALID",
        ),
    )
    op.add_column(
        "local_license_states",
        sa.Column("highest_observed_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("local_license_states", "highest_observed_at")
    op.drop_column("local_license_states", "policy_status")
    op.drop_column("local_license_states", "last_central_failure_at")
    op.drop_column("local_license_states", "grace_deadline_at")
    op.drop_column("local_license_states", "next_check_due_at")
