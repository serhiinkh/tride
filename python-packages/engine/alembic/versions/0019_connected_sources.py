"""connected sources

Revision ID: 0019
Revises: 0018
Create Date: 2026-05-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0019"
down_revision: Union[str, None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "connected_sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("root_external_id", sa.String(length=512), nullable=True),
        sa.Column("root_name", sa.String(length=512), nullable=True),
        sa.Column("scopes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("encrypted_credentials", sa.Text(), nullable=True),
        sa.Column("credential_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("provider_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_connected_sources_next_sync_at", "connected_sources", ["next_sync_at"])
    op.create_index("ix_connected_sources_owner_user_id", "connected_sources", ["owner_user_id"])
    op.create_index("ix_connected_sources_project_id", "connected_sources", ["project_id"])
    op.create_index("ix_connected_sources_provider", "connected_sources", ["provider"])

    op.create_table(
        "connected_source_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connected_source_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=True),
        sa.Column("external_id", sa.String(length=512), nullable=False),
        sa.Column("parent_external_id", sa.String(length=512), nullable=True),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("display_path", sa.Text(), nullable=False),
        sa.Column("provider_mime_type", sa.String(length=255), nullable=True),
        sa.Column("content_mime_type", sa.String(length=255), nullable=True),
        sa.Column("version", sa.String(length=255), nullable=True),
        sa.Column("checksum", sa.String(length=128), nullable=True),
        sa.Column("external_modified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_status", sa.String(length=32), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("trashed", sa.Boolean(), nullable=False),
        sa.Column("provider_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["connected_source_id"], ["connected_sources.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["file_id"], ["files.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "connected_source_id",
            "external_id",
            name="uq_connected_source_items_source_external",
        ),
    )
    op.create_index(
        "ix_connected_source_items_connected_source_id",
        "connected_source_items",
        ["connected_source_id"],
    )
    op.create_index("ix_connected_source_items_file_id", "connected_source_items", ["file_id"])
    op.create_index(
        "ix_connected_source_items_project_id", "connected_source_items", ["project_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_connected_source_items_project_id", table_name="connected_source_items")
    op.drop_index("ix_connected_source_items_file_id", table_name="connected_source_items")
    op.drop_index(
        "ix_connected_source_items_connected_source_id",
        table_name="connected_source_items",
    )
    op.drop_table("connected_source_items")
    op.drop_index("ix_connected_sources_provider", table_name="connected_sources")
    op.drop_index("ix_connected_sources_project_id", table_name="connected_sources")
    op.drop_index("ix_connected_sources_owner_user_id", table_name="connected_sources")
    op.drop_index("ix_connected_sources_next_sync_at", table_name="connected_sources")
    op.drop_table("connected_sources")
