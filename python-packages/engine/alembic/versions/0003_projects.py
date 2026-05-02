"""drop workspaces+api_keys, introduce projects+members; rename vector_store -> store

Revision ID: 0003
Revises: 0002
Create Date: 2026-05-02

This migration is destructive — all data in chunks / vector_store_files /
vector_stores / files / api_keys / workspaces is dropped. Users + auth
tokens (from 0002) are preserved.

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from engine.config import get_settings

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- drop everything from the workspace/api_key era (in dep order) ---
    op.execute("DROP INDEX IF EXISTS ix_chunks_embedding_hnsw")
    op.drop_index("ix_chunks_content_tsv_gin", table_name="chunks")
    op.drop_table("chunks")
    op.drop_index("ix_vsf_attributes_gin", table_name="vector_store_files")
    op.drop_table("vector_store_files")
    op.drop_table("vector_stores")
    op.drop_table("files")
    op.drop_table("api_keys")
    op.drop_table("workspaces")
    postgresql.ENUM(name="vsf_status").drop(op.get_bind(), checkfirst=True)

    dim = get_settings().embedding_dim

    # --- new enums ---
    store_file_status = postgresql.ENUM(
        "in_progress", "completed", "failed", name="store_file_status", create_type=True
    )
    store_file_status.create(op.get_bind(), checkfirst=True)

    project_role = postgresql.ENUM("owner", "member", name="project_role", create_type=True)
    project_role.create(op.get_bind(), checkfirst=True)

    # --- projects ---
    op.create_table(
        "projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    # --- project_members (composite PK) ---
    op.create_table(
        "project_members",
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "role",
            postgresql.ENUM(name="project_role", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    # secondary index for "what projects is this user a member of?"
    op.create_index(
        "ix_project_members_user_id", "project_members", ["user_id"]
    )

    # --- stores (was vector_stores; project-scoped, with is_default flag) ---
    op.create_table(
        "stores",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("embedding_dim", sa.Integer, nullable=False),
        sa.Column(
            "is_default", sa.Boolean, nullable=False, server_default=sa.false()
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    # exactly one default store per project
    op.execute(
        "CREATE UNIQUE INDEX uq_stores_project_default ON stores (project_id) WHERE is_default"
    )

    # --- files (project-scoped) ---
    op.create_table(
        "files",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("filename", sa.String(512), nullable=False),
        sa.Column("mime_type", sa.String(255), nullable=False),
        sa.Column("byte_size", sa.BigInteger, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("project_id", "sha256", name="uq_files_project_sha"),
    )

    # --- store_files (was vector_store_files) ---
    op.create_table(
        "store_files",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "file_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("files.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(name="store_file_status", create_type=False),
            nullable=False,
            server_default="in_progress",
        ),
        sa.Column(
            "attributes", postgresql.JSONB, nullable=False, server_default="{}"
        ),
        sa.Column(
            "chunking_strategy", postgresql.JSONB, nullable=False, server_default="{}"
        ),
        sa.Column("pending_chunk_count", sa.Integer, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_store_files_attributes_gin",
        "store_files",
        ["attributes"],
        postgresql_using="gin",
    )

    # --- chunks (project-scoped + store-scoped + store_file-scoped) ---
    op.create_table(
        "chunks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "store_file_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("store_files.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column(
            "content_tsv",
            postgresql.TSVECTOR,
            sa.Computed("to_tsvector('english', content)", persisted=True),
        ),
        sa.Column("embedding", Vector(dim), nullable=True),
        sa.Column("page_no", sa.Integer, nullable=True),
        sa.Column("token_count", sa.Integer, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_chunks_content_tsv_gin",
        "chunks",
        ["content_tsv"],
        postgresql_using="gin",
    )
    op.execute(
        "CREATE INDEX ix_chunks_embedding_hnsw ON chunks "
        "USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    )


def downgrade() -> None:
    # Best-effort reversal. Loses all data either direction.
    op.execute("DROP INDEX IF EXISTS ix_chunks_embedding_hnsw")
    op.drop_index("ix_chunks_content_tsv_gin", table_name="chunks")
    op.drop_table("chunks")
    op.drop_index("ix_store_files_attributes_gin", table_name="store_files")
    op.drop_table("store_files")
    op.drop_table("files")
    op.execute("DROP INDEX IF EXISTS uq_stores_project_default")
    op.drop_table("stores")
    op.drop_index("ix_project_members_user_id", table_name="project_members")
    op.drop_table("project_members")
    op.drop_table("projects")
    postgresql.ENUM(name="project_role").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="store_file_status").drop(op.get_bind(), checkfirst=True)
    # not recreating workspaces / api_keys / vector_stores etc — they're gone for good
