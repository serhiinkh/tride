"""Who is in the Google groups that connected files are shared with

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-29

Additive.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0041"
down_revision: Union[str, None] = "0040"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "group_connections",
        sa.Column("provider", sa.String(64), primary_key=True),
        sa.Column("account_email", sa.String(320), nullable=False),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "connected_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_table(
        "access_groups",
        sa.Column("email", sa.String(320), primary_key=True),
        sa.Column("readable", sa.Boolean(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "access_group_members",
        sa.Column(
            "group_email",
            sa.String(320),
            sa.ForeignKey("access_groups.email", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("value", sa.String(320), primary_key=True),
    )


def downgrade() -> None:
    op.drop_table("access_group_members")
    op.drop_table("access_groups")
    op.drop_table("group_connections")
