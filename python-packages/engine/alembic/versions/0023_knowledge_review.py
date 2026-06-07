"""project knowledge review state

Revision ID: 0023
Revises: 0022
Create Date: 2026-06-06
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0023"
down_revision: Union[str, None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "knowledge_review_interval_days",
            sa.Integer(),
            nullable=False,
            server_default="3",
        ),
    )
    op.add_column(
        "projects",
        sa.Column("knowledge_review_last_run_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.alter_column("projects", "knowledge_review_interval_days", server_default=None)


def downgrade() -> None:
    op.drop_column("projects", "knowledge_review_last_run_at")
    op.drop_column("projects", "knowledge_review_interval_days")
