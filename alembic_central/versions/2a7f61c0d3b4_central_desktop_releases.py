"""Add verified Central Desktop release records and update policy."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID


revision: str = "2a7f61c0d3b4"
down_revision: Union[str, None] = "c7f1a9d2e4b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.create_table(
        "central_releases",
        sa.Column("release_id", GUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("platform", sa.String(32), nullable=False),
        sa.Column("architecture", sa.String(32), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), server_default="published", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
        sa.Column("withdrawn_by_user_id", GUID(as_uuid=True)),
        sa.Column("withdrawal_reason", sa.Text()),
        sa.CheckConstraint("status IN ('published', 'withdrawn')", name="ck_central_releases_status"),
        sa.ForeignKeyConstraint(["withdrawn_by_user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("release_id"),
        sa.UniqueConstraint(
            "version", "platform", "architecture", "channel",
            name="uq_central_release_target_version",
        ),
    )
    op.create_table(
        "central_update_policy",
        sa.Column("policy_id", sa.Integer(), nullable=False),
        sa.Column("distribution_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("mandatory", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("auto_download", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("minimum_supported_version", sa.String(64)),
        sa.Column("check_interval_seconds", sa.Integer(), server_default="21600", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by_user_id", GUID(as_uuid=True)),
        sa.CheckConstraint("policy_id = 1", name="ck_central_update_policy_singleton"),
        sa.CheckConstraint(
            "check_interval_seconds BETWEEN 900 AND 604800",
            name="ck_central_update_policy_interval",
        ),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("policy_id"),
    )
    op.execute(
        sa.text(
            "INSERT INTO central_update_policy "
            "(policy_id, distribution_enabled, mandatory, auto_download, check_interval_seconds) "
            "VALUES (1, true, false, true, 21600)"
        )
    )


def downgrade() -> None:
    op.drop_table("central_update_policy")
    op.drop_table("central_releases")
