"""Who can open a connected file at its provider

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-29

Additive.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0039"
down_revision: Union[str, None] = "0038"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "file_access",
        sa.Column(
            "file_id",
            sa.Uuid(),
            sa.ForeignKey("files.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("value", sa.String(320), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("files", sa.Column("access_checked_at", sa.DateTime(timezone=True)))
    op.add_column("connected_sources", sa.Column("access_checked_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("connected_sources", "access_checked_at")
    op.drop_column("files", "access_checked_at")
    op.drop_table("file_access")
