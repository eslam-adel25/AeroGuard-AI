"""Add Central EdDSA signing-key metadata.

Revision ID: f5d1a2c9b473
Revises: c081fac4b37a
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID


revision: str = "f5d1a2c9b473"
down_revision: Union[str, None] = "c081fac4b37a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "central_signing_keys",
        sa.Column("signing_key_id", GUID(as_uuid=True), nullable=False),
        sa.Column("kid", sa.String(length=64), nullable=False),
        sa.Column("issuer", sa.String(length=255), nullable=False),
        sa.Column(
            "algorithm",
            sa.String(length=16),
            server_default="EdDSA",
            nullable=False,
        ),
        sa.Column("public_jwk", sa.JSON(), nullable=False),
        sa.Column("thumbprint", sa.String(length=64), nullable=False),
        sa.Column("provider_reference", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("replaces_key_id", GUID(as_uuid=True), nullable=True),
        sa.Column("created_by_user_id", GUID(as_uuid=True), nullable=False),
        sa.Column("activated_by_user_id", GUID(as_uuid=True), nullable=True),
        sa.Column("retired_by_user_id", GUID(as_uuid=True), nullable=True),
        sa.Column("revoked_by_user_id", GUID(as_uuid=True), nullable=True),
        sa.Column("revocation_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "algorithm = 'EdDSA'",
            name="ck_central_signing_keys_algorithm",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'retired', 'revoked')",
            name="ck_central_signing_keys_status",
        ),
        sa.CheckConstraint(
            "(status = 'revoked' AND revoked_at IS NOT NULL AND "
            "revoked_by_user_id IS NOT NULL AND revocation_reason IS NOT NULL) "
            "OR status != 'revoked'",
            name="ck_central_signing_keys_revocation_metadata",
        ),
        sa.ForeignKeyConstraint(
            ["replaces_key_id"],
            ["central_signing_keys.signing_key_id"],
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["activated_by_user_id"],
            ["users.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["retired_by_user_id"],
            ["users.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_user_id"],
            ["users.user_id"],
        ),
        sa.PrimaryKeyConstraint("signing_key_id"),
        sa.UniqueConstraint("kid", name="uq_central_signing_keys_kid"),
    )
    op.create_index(
        "uq_central_signing_keys_one_active_per_issuer",
        "central_signing_keys",
        ["issuer"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        sqlite_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_central_signing_keys_one_active_per_issuer",
        table_name="central_signing_keys",
    )
    op.drop_table("central_signing_keys")
