"""Vectors of more than one embedding model

Revision ID: 0047
Revises: 0046

The vectors in `chunks` and `ticket_chunks` stay where they are and count as one set. Those of
other models go into tables of their own, which can hold vectors of any size.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector


revision: str = "0047"
down_revision: Union[str, None] = "0046"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# An index needs a fixed size. Other sizes work too, but every text is compared. The indexes are
# made here because the worker in Google Cloud may not create any.
_INDEXED_SIZES = (768, 1024, 1536)


def upgrade() -> None:
    op.create_table(
        "embedding_sets",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column("provider", sa.String(50), nullable=True),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("in_columns", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "uq_embedding_sets_in_columns",
        "embedding_sets",
        ["in_columns"],
        unique=True,
        postgresql_where=sa.text("in_columns"),
    )
    for name in ("active_set_id", "next_set_id"):
        op.add_column(
            "embedding_state",
            sa.Column(name, sa.Integer(), sa.ForeignKey("embedding_sets.id"), nullable=True),
        )
    op.add_column(
        "embedding_state", sa.Column("step", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "embedding_state", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "embedding_state",
        sa.Column("started_with", sa.Integer(), server_default="0", nullable=False),
    )
    for table, chunks in (("chunk_vectors", "chunks"), ("ticket_chunk_vectors", "ticket_chunks")):
        op.create_table(
            table,
            sa.Column(
                "set_id",
                sa.Integer(),
                sa.ForeignKey("embedding_sets.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column(
                "chunk_id",
                sa.Uuid(),
                sa.ForeignKey(f"{chunks}.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("embedding", Vector(), nullable=False),
        )
        op.create_index(f"ix_{table}_chunk_id", table, ["chunk_id"])
        for size in _INDEXED_SIZES:
            op.execute(
                f"CREATE INDEX ix_{table}_hnsw_{size} ON {table} "
                f"USING hnsw ((embedding::vector({size})) vector_cosine_ops) "
                f"WHERE vector_dims(embedding) = {size}"
            )
    # Tickets that are prepared with another model have no vector in this column.
    op.alter_column("ticket_chunks", "embedding", nullable=True)


def downgrade() -> None:
    # Retain additive tables so older application versions remain compatible.
    pass
