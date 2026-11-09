"""Add Central device-bound revocation tickets and durable events."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID

revision: str = "c7f1a9d2e4b6"
down_revision: Union[str, None] = "a6d9e2f41730"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "central_revocation_tickets",
        sa.Column("ticket_id", GUID(as_uuid=True), primary_key=True),
        sa.Column("ticket_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("customer_profile_id", GUID(as_uuid=True), nullable=False),
        sa.Column("device_id", GUID(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["customer_profile_id"], ["customer_profiles.customer_profile_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["device_id"], ["central_devices.device_id"], ondelete="CASCADE"),
    )
    op.create_index("ix_central_revocation_tickets_device_id", "central_revocation_tickets", ["device_id"])
    op.create_index("ix_central_revocation_tickets_customer_profile_id", "central_revocation_tickets", ["customer_profile_id"])
    op.create_table(
        "central_revocation_events",
        sa.Column("event_id", GUID(as_uuid=True), primary_key=True),
        sa.Column("customer_profile_id", GUID(as_uuid=True), nullable=False),
        sa.Column("device_id", GUID(as_uuid=True), nullable=False),
        sa.Column("license_id", GUID(as_uuid=True), nullable=False),
        sa.Column("entitlement_version", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("signed_event", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("delivery_status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_error_code", sa.String(64)),
        sa.Column("last_error_at", sa.DateTime(timezone=True)),
        sa.Column("poisoned_at", sa.DateTime(timezone=True)),
        sa.Column("connection_id", GUID(as_uuid=True)),
        sa.Column("delivery_expires_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["customer_profile_id"], ["customer_profiles.customer_profile_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["device_id"], ["central_devices.device_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["license_id"], ["central_licenses.license_id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_central_revocation_events_device_id", "central_revocation_events", ["device_id"])
    op.create_index("ix_central_revocation_events_customer_profile_id", "central_revocation_events", ["customer_profile_id"])
    op.create_table(
        "central_revocation_connections",
        sa.Column("device_id", GUID(as_uuid=True), primary_key=True),
        sa.Column("customer_profile_id", GUID(as_uuid=True), nullable=False),
        sa.Column("connection_id", GUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["customer_profile_id"], ["customer_profiles.customer_profile_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["device_id"], ["central_devices.device_id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_central_revocation_connections_lease_expires_at",
        "central_revocation_connections",
        ["lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_central_revocation_connections_lease_expires_at",
        table_name="central_revocation_connections",
    )
    op.drop_table("central_revocation_connections")
    op.drop_index("ix_central_revocation_events_device_id", table_name="central_revocation_events")
    op.drop_index("ix_central_revocation_events_customer_profile_id", table_name="central_revocation_events")
    op.drop_table("central_revocation_events")
    op.drop_index("ix_central_revocation_tickets_device_id", table_name="central_revocation_tickets")
    op.drop_index("ix_central_revocation_tickets_customer_profile_id", table_name="central_revocation_tickets")
    op.drop_table("central_revocation_tickets")
