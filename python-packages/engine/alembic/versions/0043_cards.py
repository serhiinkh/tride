"""Cards of tickets, chat threads and documents, their connections and who may see them

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-30

Additive.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "0043"
down_revision: Union[str, None] = "0042"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _time(name: str, **options) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **options)


def _list(name: str) -> sa.Column:
    return sa.Column(name, sa.JSON(), server_default="[]", nullable=False)


def upgrade() -> None:
    op.create_table(
        "cards",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("external_id", sa.String(512), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="CASCADE")),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("status", sa.String(128), nullable=True),
        sa.Column("place", sa.JSON(), nullable=True),
        _list("people"),
        _list("topics"),
        _list("exact_words"),
        _list("decisions"),
        sa.Column("names", JSONB(), server_default="[]", nullable=False),
        sa.Column("mentions", JSONB(), server_default="[]", nullable=False),
        sa.Column("chunk_ids", JSONB(), server_default="[]", nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=True),
        sa.Column("compared_hash", sa.String(64), nullable=True),
        sa.Column("format_version", sa.Integer(), nullable=False),
        _time("happened_at", nullable=True),
        sa.Column("date_precision", sa.String(8), nullable=True),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        _time("updated_at", server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("project_id", "source", "external_id", name="uq_cards_source"),
    )
    op.create_index("ix_cards_file_id", "cards", ["file_id"])
    op.create_index("ix_cards_names", "cards", ["names"], postgresql_using="gin")
    op.create_index("ix_cards_mentions", "cards", ["mentions"], postgresql_using="gin")
    op.create_table(
        "card_connections",
        sa.Column(
            "from_card_id",
            sa.Uuid(),
            sa.ForeignKey("cards.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "to_card_id",
            sa.Uuid(),
            sa.ForeignKey("cards.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("kind", sa.String(32), primary_key=True),
        sa.Column("found_by", sa.String(16), nullable=False),
        _time("happened_at", nullable=True),
        _time("ended_at", nullable=True),
        sa.CheckConstraint("from_card_id <> to_card_id", name="ck_card_connections_two_cards"),
    )
    op.create_index("ix_card_connections_to_card_id", "card_connections", ["to_card_id"])
    op.create_table(
        "card_readers",
        sa.Column(
            "card_id", sa.Uuid(), sa.ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        _time("checked_at", nullable=False),
    )
    op.create_index("ix_card_readers_user_id", "card_readers", ["user_id"])


def downgrade() -> None:
    op.drop_table("card_readers")
    op.drop_table("card_connections")
    op.drop_table("cards")
