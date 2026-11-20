"""Allow Central-only federated users without local password credentials.

Revision ID: e4b7c1d9a602
Revises: c3e8f1a2b7d4
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e4b7c1d9a602"
down_revision: Union[str, None] = "c3e8f1a2b7d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "password_hash",
            existing_type=sa.Text(),
            nullable=True,
        )


def downgrade() -> None:
    connection = op.get_bind()
    has_federated_users = connection.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE password_hash IS NULL)")
    ).scalar()
    if has_federated_users:
        raise RuntimeError(
            "Cannot restore password_hash NOT NULL while federated users exist."
        )
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "password_hash",
            existing_type=sa.Text(),
            nullable=False,
        )
