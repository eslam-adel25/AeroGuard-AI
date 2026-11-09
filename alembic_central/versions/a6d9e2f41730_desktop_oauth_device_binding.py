"""Add Central Desktop OAuth, devices, and one-time handoff records.

Revision ID: a6d9e2f41730
Revises: f5d1a2c9b473
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID


revision: str = "a6d9e2f41730"
down_revision: Union[str, None] = "f5d1a2c9b473"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "central_devices",
        sa.Column("device_id", GUID(as_uuid=True), nullable=False),
        sa.Column("customer_profile_id", GUID(as_uuid=True), nullable=False),
        sa.Column("user_id", GUID(as_uuid=True), nullable=False),
        sa.Column("public_jwk", sa.JSON(), nullable=False),
        sa.Column("thumbprint", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("app_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_user_id", GUID(as_uuid=True), nullable=True),
        sa.Column("revocation_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("status IN ('active', 'revoked')", name="ck_central_devices_status"),
        sa.CheckConstraint(
            "(status = 'revoked' AND revoked_at IS NOT NULL AND "
            "revoked_by_user_id IS NOT NULL AND revocation_reason IS NOT NULL) "
            "OR status != 'revoked'",
            name="ck_central_devices_revocation_metadata",
        ),
        sa.ForeignKeyConstraint(
            ["customer_profile_id"],
            ["customer_profiles.customer_profile_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["revoked_by_user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("device_id"),
        sa.UniqueConstraint(
            "customer_profile_id",
            "thumbprint",
            name="uq_central_devices_profile_thumbprint",
        ),
    )
    op.create_index(
        "ix_central_devices_customer_profile_id",
        "central_devices",
        ["customer_profile_id"],
    )
    op.create_index("ix_central_devices_user_id", "central_devices", ["user_id"])

    op.create_table(
        "central_oauth_codes",
        sa.Column("authorization_id", GUID(as_uuid=True), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("redirect_uri", sa.String(length=512), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("code_challenge", sa.String(length=128), nullable=False),
        sa.Column("user_id", GUID(as_uuid=True), nullable=False),
        sa.Column("customer_profile_id", GUID(as_uuid=True), nullable=False),
        sa.Column("device_public_jwk", sa.JSON(), nullable=False),
        sa.Column("device_thumbprint", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("app_version", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["customer_profile_id"],
            ["customer_profiles.customer_profile_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("authorization_id"),
        sa.UniqueConstraint("code_hash", name="uq_central_oauth_codes_code_hash"),
    )

    op.create_table(
        "central_dpop_proofs",
        sa.Column("proof_id", GUID(as_uuid=True), nullable=False),
        sa.Column("thumbprint", sa.String(length=64), nullable=False),
        sa.Column("jti", sa.String(length=200), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("proof_id"),
        sa.UniqueConstraint(
            "thumbprint",
            "jti",
            name="uq_central_dpop_proof_thumbprint_jti",
        ),
    )
    op.create_index(
        "ix_central_dpop_proofs_expires_at",
        "central_dpop_proofs",
        ["expires_at"],
    )

    op.create_table(
        "central_local_exchange_tickets",
        sa.Column("ticket_id", GUID(as_uuid=True), nullable=False),
        sa.Column("ticket_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", GUID(as_uuid=True), nullable=False),
        sa.Column("customer_profile_id", GUID(as_uuid=True), nullable=False),
        sa.Column("device_id", GUID(as_uuid=True), nullable=False),
        sa.Column("audience", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["customer_profile_id"],
            ["customer_profiles.customer_profile_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["central_devices.device_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("ticket_id"),
        sa.UniqueConstraint(
            "ticket_hash",
            name="uq_central_local_exchange_tickets_ticket_hash",
        ),
    )

    with op.batch_alter_table("refresh_tokens") as batch_op:
        batch_op.add_column(
            sa.Column("token_family_id", GUID(as_uuid=True), nullable=True),
        )
        batch_op.add_column(
            sa.Column("central_device_id", GUID(as_uuid=True), nullable=True),
        )
        batch_op.add_column(
            sa.Column("key_thumbprint", sa.String(length=64), nullable=True),
        )
        batch_op.create_index(
            "ix_refresh_tokens_token_family_id",
            ["token_family_id"],
        )
        batch_op.create_index(
            "ix_refresh_tokens_central_device_id",
            ["central_device_id"],
        )
        batch_op.create_foreign_key(
            "fk_refresh_tokens_central_device_id",
            "central_devices",
            ["central_device_id"],
            ["device_id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("refresh_tokens") as batch_op:
        batch_op.drop_constraint(
            "fk_refresh_tokens_central_device_id",
            type_="foreignkey",
        )
        batch_op.drop_index("ix_refresh_tokens_central_device_id")
        batch_op.drop_index("ix_refresh_tokens_token_family_id")
        batch_op.drop_column("key_thumbprint")
        batch_op.drop_column("central_device_id")
        batch_op.drop_column("token_family_id")
    op.drop_table("central_local_exchange_tickets")
    op.drop_index("ix_central_dpop_proofs_expires_at", table_name="central_dpop_proofs")
    op.drop_table("central_dpop_proofs")
    op.drop_table("central_oauth_codes")
    op.drop_index("ix_central_devices_user_id", table_name="central_devices")
    op.drop_index(
        "ix_central_devices_customer_profile_id",
        table_name="central_devices",
    )
    op.drop_table("central_devices")
