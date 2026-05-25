"""connected source ignored items

Revision ID: 0021
Revises: 0020
Create Date: 2026-05-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0021"
down_revision: Union[str, None] = "0020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "connected_source_items",
        sa.Column("ignored_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "connected_source_items",
        sa.Column("ignored_by_user_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_connected_source_items_ignored_by_user_id_users",
        "connected_source_items",
        "users",
        ["ignored_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_connected_source_items_ignored_by_user_id",
        "connected_source_items",
        ["ignored_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_connected_source_items_ignored_by_user_id",
        table_name="connected_source_items",
    )
    op.drop_constraint(
        "fk_connected_source_items_ignored_by_user_id_users",
        "connected_source_items",
        type_="foreignkey",
    )
    op.drop_column("connected_source_items", "ignored_by_user_id")
    op.drop_column("connected_source_items", "ignored_at")
