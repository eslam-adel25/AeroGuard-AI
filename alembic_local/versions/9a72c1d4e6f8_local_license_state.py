"""Persist Local signed-license state and device binding.

Revision ID: 9a72c1d4e6f8
Revises: c9317d50a6e2
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID


revision: str = "9a72c1d4e6f8"
down_revision: Union[str, None] = "c9317d50a6e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "local_sessions",
        sa.Column("central_device_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "local_sessions",
        sa.Column("device_thumbprint", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_local_sessions_central_device_id",
        "local_sessions",
        ["central_device_id"],
        unique=False,
    )
    op.create_table(
        "local_license_states",
        sa.Column("singleton_id", sa.Integer(), nullable=False),
        sa.Column("customer_profile_id", GUID(as_uuid=True), nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=False),
        sa.Column("license_id", sa.String(length=36), nullable=False),
        sa.Column("subscription_id", sa.String(length=36), nullable=False),
        sa.Column("kid", sa.String(length=32), nullable=False),
        sa.Column("jti", sa.String(length=36), nullable=False),
        sa.Column("artifact_hash", sa.String(length=64), nullable=False),
        sa.Column("entitlement_version", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("issued_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("last_verified_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("last_synced_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("validation_status", sa.String(length=32), nullable=False),
        sa.Column("signed_artifact", sa.Text(), nullable=False),
        sa.Column("subscription_status", sa.String(length=16), nullable=False),
        sa.Column("camera_quota", sa.Integer(), nullable=True),
        sa.Column("device_quota", sa.Integer(), nullable=True),
        sa.Column("features", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "singleton_id = 1", name="ck_local_license_states_singleton"
        ),
        sa.CheckConstraint(
            "entitlement_version >= 1",
            name="ck_local_license_states_version_positive",
        ),
        sa.CheckConstraint(
            "validation_status IN "
            "('NOT_ACTIVATED', 'VALID', 'EXPIRING', 'EXPIRED', 'INVALID_SIGNATURE', "
            "'UNKNOWN_SIGNING_KEY', 'CUSTOMER_MISMATCH', 'DEVICE_MISMATCH', "
            "'SUBSCRIPTION_INACTIVE', 'LICENSE_SUSPENDED', 'VERSION_ROLLBACK', "
            "'CENTRAL_UNAVAILABLE', 'STORAGE_ERROR')",
            name="ck_local_license_states_status",
        ),
        sa.ForeignKeyConstraint(
            ["customer_profile_id"],
            ["local_customer_profiles.customer_profile_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("singleton_id"),
    )


def downgrade() -> None:
    op.drop_table("local_license_states")
    op.drop_index(
        "ix_local_sessions_central_device_id",
        table_name="local_sessions",
    )
    op.drop_column("local_sessions", "device_thumbprint")
    op.drop_column("local_sessions", "central_device_id")
