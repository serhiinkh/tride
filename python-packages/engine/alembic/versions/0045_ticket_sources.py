"""Projects of Jira that a Tride project reads

Revision ID: 0045
Revises: 0044
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "0045"
down_revision: Union[str, None] = "0044"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ticket_sources",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("site_id", sa.String(255), nullable=False),
        sa.Column("site_name", sa.String(255), nullable=False),
        sa.Column("site_url", sa.Text(), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("key", sa.String(255), nullable=False),
        sa.Column("name", sa.String(512), nullable=False),
        sa.Column(
            "added_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("read_until", JSONB(), server_default="{}", nullable=False),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "project_id", "provider", "site_id", "external_id", name="uq_ticket_sources"
        ),
    )
    op.create_index("ix_ticket_sources_next_sync_at", "ticket_sources", ["next_sync_at"])
    op.add_column("cards", sa.Column("links", sa.JSON(), server_default="[]", nullable=False))
    op.add_column(
        "cards",
        sa.Column(
            "ticket_source_id",
            sa.Uuid(),
            sa.ForeignKey("ticket_sources.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_index("ix_cards_ticket_source_id", "cards", ["ticket_source_id"])


def downgrade() -> None:
    # Without their source nothing would keep these cards up to date.
    op.execute("DELETE FROM cards WHERE ticket_source_id IS NOT NULL")
    op.drop_index("ix_cards_ticket_source_id", "cards")
    op.drop_column("cards", "ticket_source_id")
    op.drop_column("cards", "links")
    op.drop_table("ticket_sources")
