"""Background jobs, how often each was tried, and the ones Tride gave up on

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-29

Additive.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0042"
down_revision: Union[str, None] = "0041"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _time(name: str, **options) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **options)


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("task", sa.String(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("trace_context", sa.JSON(), nullable=True),
        sa.Column("tries", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        _time("run_at", server_default=sa.func.now(), nullable=False),
        _time("alive_at", nullable=True),
        _time("sent_at", nullable=True),
        _time("failed_at", nullable=True),
    )
    op.create_index(
        "ix_jobs_run_at", "jobs", ["run_at"], postgresql_where=sa.text("failed_at IS NULL")
    )


def downgrade() -> None:
    op.drop_table("jobs")
