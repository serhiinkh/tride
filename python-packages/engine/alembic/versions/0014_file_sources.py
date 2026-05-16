"""file source ownership metadata

Revision ID: 0014
Revises: 0013
Create Date: 2026-05-16
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "files",
        sa.Column(
            "source_type",
            sa.String(length=32),
            nullable=False,
            server_default="direct_upload",
        ),
    )
    op.add_column(
        "files",
        sa.Column("source_provider", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "files",
        sa.Column("external_id", sa.String(length=512), nullable=True),
    )
    op.alter_column("files", "source_type", server_default=None)


def downgrade() -> None:
    op.drop_column("files", "external_id")
    op.drop_column("files", "source_provider")
    op.drop_column("files", "source_type")
