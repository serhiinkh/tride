"""Text of tickets for search

Revision ID: 0046
Revises: 0045
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector


revision: str = "0046"
down_revision: Union[str, None] = "0045"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Both tables hold vectors of the same model, and the settings may name another size.
    size = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT atttypmod FROM pg_attribute "
                "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
            )
        )
        .scalar_one()
    )
    op.create_table(
        "ticket_texts",
        sa.Column(
            "card_id", sa.Uuid(), sa.ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("discussion_hash", sa.String(64), nullable=True),
        sa.Column("summary_hash", sa.String(64), nullable=True),
        sa.Column("summary_tries", sa.Integer(), server_default="0", nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("indexed_hash", sa.String(64), nullable=True),
        sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "ticket_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "card_id", sa.Uuid(), sa.ForeignKey("cards.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(size), nullable=False),
    )
    op.create_index("ix_ticket_chunks_project_id", "ticket_chunks", ["project_id"])
    op.create_index("ix_ticket_chunks_card_id", "ticket_chunks", ["card_id"])
    op.execute(
        "CREATE INDEX ix_ticket_chunks_embedding_hnsw ON ticket_chunks "
        "USING hnsw (embedding vector_cosine_ops)"
    )
    op.execute(
        "CREATE INDEX ix_ticket_chunks_content_bm25 ON ticket_chunks "
        "USING bm25 (content) WITH (text_config = 'english')"
    )


def downgrade() -> None:
    op.drop_table("ticket_chunks")
    op.drop_table("ticket_texts")
