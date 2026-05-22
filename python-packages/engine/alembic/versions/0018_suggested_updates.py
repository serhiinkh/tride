"""suggested updates

Revision ID: 0018
Revises: 0017
Create Date: 2026-05-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0018"
down_revision: Union[str, None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    status = postgresql.ENUM(
        "open",
        "resolved",
        "dismissed",
        name="suggested_update_status",
        create_type=False,
    )
    status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "suggested_updates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_file_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("files.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("target_file_sha256", sa.String(64), nullable=False),
        sa.Column("status", status, nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("problem", sa.Text(), nullable=False),
        sa.Column("suggested_content", sa.Text(), nullable=True),
        sa.Column("patch", sa.Text(), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("citations", postgresql.JSONB(), nullable=False),
        sa.Column("source_client_id", sa.String(64), nullable=True),
        sa.Column(
            "source_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_suggested_updates_project_id", "suggested_updates", ["project_id"])
    op.create_index(
        "ix_suggested_updates_target_file_id",
        "suggested_updates",
        ["target_file_id"],
    )
    op.create_index("ix_suggested_updates_status", "suggested_updates", ["status"])


def downgrade() -> None:
    op.drop_index("ix_suggested_updates_status", table_name="suggested_updates")
    op.drop_index("ix_suggested_updates_target_file_id", table_name="suggested_updates")
    op.drop_index("ix_suggested_updates_project_id", table_name="suggested_updates")
    op.drop_table("suggested_updates")
    postgresql.ENUM(name="suggested_update_status").drop(op.get_bind(), checkfirst=True)
