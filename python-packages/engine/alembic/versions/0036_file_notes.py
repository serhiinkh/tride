"""Notes on files that Tride cannot edit

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-26

Additive. A note is also a chunk of its file, so that search finds it.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0036"
down_revision: Union[str, None] = "0035"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "file_notes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "file_id",
            sa.Uuid(),
            sa.ForeignKey("files.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "suggested_update_id",
            sa.Uuid(),
            sa.ForeignKey("suggested_updates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("old_text", sa.Text(), nullable=False),
        sa.Column("new_text", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.add_column("chunks", sa.Column("file_note_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_chunks_file_note_id",
        "chunks",
        "file_notes",
        ["file_note_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_chunks_file_note_id",
        "chunks",
        ["file_note_id"],
        postgresql_where=sa.text("file_note_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("DELETE FROM chunks WHERE file_note_id IS NOT NULL")
    op.drop_index("ix_chunks_file_note_id", table_name="chunks")
    op.drop_constraint("fk_chunks_file_note_id", "chunks", type_="foreignkey")
    op.drop_column("chunks", "file_note_id")
    op.drop_table("file_notes")
