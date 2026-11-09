"""Add a persisted Owner rejection workflow.

Revision ID: 007_owner_rejection_metadata
Revises: 006_customer_tenant_membership
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "007_owner_rejection_metadata"
down_revision: Union[str, None] = "006_customer_tenant_membership"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WORKFLOW_CONSTRAINT = "ck_customer_profiles_workflow_status"
REJECTION_CONSTRAINT = "ck_customer_profiles_rejection_metadata"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("customer_profiles", schema="public"):
        raise RuntimeError("Required table public.customer_profiles is missing.")

    columns = {
        column["name"]
        for column in inspector.get_columns("customer_profiles", schema="public")
    }
    if not {
        "workflow_status",
        "account_status",
        "user_id",
    }.issubset(columns):
        raise RuntimeError(
            "The customer_profiles table is missing required workflow columns."
        )

    op.add_column(
        "customer_profiles",
        sa.Column("rejection_message", sa.String(length=1000), nullable=True),
        schema="public",
    )
    op.add_column(
        "customer_profiles",
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        schema="public",
    )
    op.add_column(
        "customer_profiles",
        sa.Column("rejected_by_user_id", sa.UUID(), nullable=True),
        schema="public",
    )
    op.create_foreign_key(
        "fk_customer_profiles_rejected_by_user",
        "customer_profiles",
        "users",
        ["rejected_by_user_id"],
        ["user_id"],
        source_schema="public",
        referent_schema="public",
    )
    op.drop_constraint(
        WORKFLOW_CONSTRAINT,
        "customer_profiles",
        type_="check",
        schema="public",
    )
    op.create_check_constraint(
        WORKFLOW_CONSTRAINT,
        "customer_profiles",
        "workflow_status IN "
        "('AWAITING_EMAIL_VERIFICATION', 'UNREAD', 'UNDER_REVIEW', "
        "'PLATFORM_CUSTOMER', 'REJECTED')",
        schema="public",
    )
    op.create_check_constraint(
        REJECTION_CONSTRAINT,
        "customer_profiles",
        "workflow_status != 'REJECTED' OR "
        "(account_status = 'PENDING' AND "
        "rejection_message IS NOT NULL AND "
        "length(trim(rejection_message)) > 0 AND "
        "rejected_at IS NOT NULL AND rejected_by_user_id IS NOT NULL)",
        schema="public",
    )


def downgrade() -> None:
    bind = op.get_bind()
    rejected_count = bind.execute(
        sa.text(
            "SELECT count(*) FROM public.customer_profiles "
            "WHERE workflow_status = 'REJECTED'"
        )
    ).scalar_one()
    if rejected_count:
        raise RuntimeError(
            "Rejected customer workflows exist; preserve them and use a separately "
            "reviewed transition before downgrading."
        )

    op.drop_constraint(
        REJECTION_CONSTRAINT,
        "customer_profiles",
        type_="check",
        schema="public",
    )
    op.drop_constraint(
        WORKFLOW_CONSTRAINT,
        "customer_profiles",
        type_="check",
        schema="public",
    )
    op.create_check_constraint(
        WORKFLOW_CONSTRAINT,
        "customer_profiles",
        "workflow_status IN "
        "('AWAITING_EMAIL_VERIFICATION', 'UNREAD', 'UNDER_REVIEW', "
        "'PLATFORM_CUSTOMER')",
        schema="public",
    )
    op.drop_constraint(
        "fk_customer_profiles_rejected_by_user",
        "customer_profiles",
        type_="foreignkey",
        schema="public",
    )
    op.drop_column("customer_profiles", "rejected_by_user_id", schema="public")
    op.drop_column("customer_profiles", "rejected_at", schema="public")
    op.drop_column("customer_profiles", "rejection_message", schema="public")
