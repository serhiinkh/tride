"""document metadata cards

Revision ID: 0022
Revises: 0021
Create Date: 2026-06-05
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0022"
down_revision: Union[str, None] = "0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "document_metadata",
        sa.Column(
            "file_id",
            sa.Uuid(),
            sa.ForeignKey("files.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("document_kind", sa.Text(), nullable=True),
        sa.Column("artifact_role", sa.Text(), nullable=True),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_modified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("entities", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("topics", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("status_signals", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("metadata_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column(
            "extracted_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_document_metadata_project_id", "document_metadata", ["project_id"])
    op.create_index("ix_document_metadata_event_at", "document_metadata", ["event_at"])
    op.create_index("ix_document_metadata_effective_at", "document_metadata", ["effective_at"])
    op.create_index(
        "ix_document_metadata_entities_gin",
        "document_metadata",
        ["entities"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_document_metadata_topics_gin",
        "document_metadata",
        ["topics"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_document_metadata_topics_gin", table_name="document_metadata")
    op.drop_index("ix_document_metadata_entities_gin", table_name="document_metadata")
    op.drop_index("ix_document_metadata_effective_at", table_name="document_metadata")
    op.drop_index("ix_document_metadata_event_at", table_name="document_metadata")
    op.drop_index("ix_document_metadata_project_id", table_name="document_metadata")
    op.drop_table("document_metadata")
