"""Add Central subscription and license authority tables.

Revision ID: c081fac4b37a
Revises: bfd7afb97a2f
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID


revision: str = "c081fac4b37a"
down_revision: Union[str, None] = "bfd7afb97a2f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "subscription_plans",
        sa.Column("plan_id", GUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("billing_interval", sa.String(20), nullable=False),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column("pricing_basis", sa.String(20), nullable=False),
        sa.Column("included_camera_count", sa.Integer()),
        sa.Column("max_camera_count", sa.Integer()),
        sa.Column("max_device_count", sa.Integer()),
        sa.Column("feature_keys", sa.JSON(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_by_user_id", GUID(as_uuid=True)),
        sa.Column("updated_by_user_id", GUID(as_uuid=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("price >= 0", name="ck_subscription_plans_price_nonnegative"),
        sa.CheckConstraint(
            "billing_interval IN ('monthly', 'quarterly', 'yearly')",
            name="ck_subscription_plans_billing_interval",
        ),
        sa.CheckConstraint(
            "pricing_basis IN ('fixed', 'per_camera')",
            name="ck_subscription_plans_pricing_basis",
        ),
        sa.CheckConstraint(
            "included_camera_count IS NULL OR included_camera_count >= 0",
            name="ck_subscription_plans_included_camera_nonnegative",
        ),
        sa.CheckConstraint(
            "max_camera_count IS NULL OR max_camera_count >= 0",
            name="ck_subscription_plans_camera_nonnegative",
        ),
        sa.CheckConstraint(
            "max_device_count IS NULL OR max_device_count >= 0",
            name="ck_subscription_plans_device_nonnegative",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.user_id"]),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("plan_id"),
        sa.UniqueConstraint("name", name="uq_subscription_plans_name"),
    )
    op.create_table(
        "customer_subscriptions",
        sa.Column("subscription_id", GUID(as_uuid=True), nullable=False),
        sa.Column("customer_profile_id", GUID(as_uuid=True), nullable=False),
        sa.Column("plan_id", GUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("price_snapshot", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency_snapshot", sa.String(3), nullable=False),
        sa.Column("billing_interval_snapshot", sa.String(20), nullable=False),
        sa.Column("pricing_basis_snapshot", sa.String(20), nullable=False),
        sa.Column("max_camera_count", sa.Integer()),
        sa.Column("max_device_count", sa.Integer()),
        sa.Column("feature_keys", sa.JSON(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True)),
        sa.Column("end_at", sa.DateTime(timezone=True)),
        sa.Column("renewal_at", sa.DateTime(timezone=True)),
        sa.Column("supersedes_subscription_id", GUID(as_uuid=True)),
        sa.Column("created_by_user_id", GUID(as_uuid=True)),
        sa.Column("updated_by_user_id", GUID(as_uuid=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('pending_payment', 'active', 'past_due', 'expired', 'suspended', 'cancelled')",
            name="ck_customer_subscriptions_status",
        ),
        sa.CheckConstraint("price_snapshot >= 0", name="ck_customer_subscriptions_price_nonnegative"),
        sa.CheckConstraint(
            "max_camera_count IS NULL OR max_camera_count >= 0",
            name="ck_customer_subscriptions_camera_nonnegative",
        ),
        sa.CheckConstraint(
            "max_device_count IS NULL OR max_device_count >= 0",
            name="ck_customer_subscriptions_device_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["customer_profile_id"],
            ["customer_profiles.customer_profile_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["plan_id"], ["subscription_plans.plan_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["supersedes_subscription_id"],
            ["customer_subscriptions.subscription_id"],
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.user_id"]),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("subscription_id"),
    )
    op.create_index(
        "ix_customer_subscriptions_customer_profile_id",
        "customer_subscriptions",
        ["customer_profile_id"],
    )
    op.create_table(
        "subscription_payments",
        sa.Column("payment_id", GUID(as_uuid=True), nullable=False),
        sa.Column("subscription_id", GUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("external_reference", sa.String(255), nullable=False),
        sa.Column("customer_note", sa.Text()),
        sa.Column("decision_note", sa.Text()),
        sa.Column("submitted_by_user_id", GUID(as_uuid=True), nullable=False),
        sa.Column("decided_by_user_id", GUID(as_uuid=True)),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('submitted', 'approved', 'rejected')",
            name="ck_subscription_payments_status",
        ),
        sa.CheckConstraint("amount >= 0", name="ck_subscription_payments_amount_nonnegative"),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["customer_subscriptions.subscription_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["submitted_by_user_id"], ["users.user_id"]),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("payment_id"),
    )
    op.create_index(
        "ix_subscription_payments_subscription_id",
        "subscription_payments",
        ["subscription_id"],
    )
    op.create_table(
        "subscription_events",
        sa.Column("event_id", GUID(as_uuid=True), nullable=False),
        sa.Column("subscription_id", GUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", GUID(as_uuid=True)),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["customer_subscriptions.subscription_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_subscription_events_subscription_id",
        "subscription_events",
        ["subscription_id"],
    )
    op.create_table(
        "central_licenses",
        sa.Column("license_id", GUID(as_uuid=True), nullable=False),
        sa.Column("customer_profile_id", GUID(as_uuid=True), nullable=False),
        sa.Column("subscription_id", GUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True)),
        sa.Column("max_camera_count", sa.Integer()),
        sa.Column("max_device_count", sa.Integer()),
        sa.Column("feature_keys", sa.JSON(), nullable=False),
        sa.Column("entitlement_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("updated_by_user_id", GUID(as_uuid=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('active', 'expired', 'suspended', 'revoked')",
            name="ck_central_licenses_status",
        ),
        sa.CheckConstraint(
            "max_camera_count IS NULL OR max_camera_count >= 0",
            name="ck_central_licenses_camera_nonnegative",
        ),
        sa.CheckConstraint(
            "max_device_count IS NULL OR max_device_count >= 0",
            name="ck_central_licenses_device_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["customer_profile_id"],
            ["customer_profiles.customer_profile_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["customer_subscriptions.subscription_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("license_id"),
        sa.UniqueConstraint("subscription_id", name="uq_central_licenses_subscription_id"),
    )
    op.create_index(
        "ix_central_licenses_customer_profile_id",
        "central_licenses",
        ["customer_profile_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_central_licenses_customer_profile_id", table_name="central_licenses")
    op.drop_table("central_licenses")
    op.drop_index("ix_subscription_events_subscription_id", table_name="subscription_events")
    op.drop_table("subscription_events")
    op.drop_index("ix_subscription_payments_subscription_id", table_name="subscription_payments")
    op.drop_table("subscription_payments")
    op.drop_index("ix_customer_subscriptions_customer_profile_id", table_name="customer_subscriptions")
    op.drop_table("customer_subscriptions")
    op.drop_table("subscription_plans")
