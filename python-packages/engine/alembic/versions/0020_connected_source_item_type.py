"""connected source item type

Revision ID: 0020
Revises: 0019
Create Date: 2026-05-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0020"
down_revision: Union[str, None] = "0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "connected_source_items",
        sa.Column(
            "item_type",
            sa.String(length=16),
            nullable=False,
            server_default="file",
        ),
    )
    op.alter_column("connected_source_items", "item_type", server_default=None)


def downgrade() -> None:
    op.drop_column("connected_source_items", "item_type")
