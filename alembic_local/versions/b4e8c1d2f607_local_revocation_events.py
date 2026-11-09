"""Persist Local revocation event identity and ordering."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b4e8c1d2f607"
down_revision: Union[str, None] = "9a72c1d4e6f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "local_revocation_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("license_id", sa.String(36), nullable=False),
        sa.Column("entitlement_version", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("accepted_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("signed_event", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("local_revocation_events")
