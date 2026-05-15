"""project-scoped API tokens

Revision ID: 0010
Revises: 0009
Create Date: 2026-05-16
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "project_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("token_prefix", sa.String(32), nullable=False),
        sa.Column("scopes", postgresql.JSONB, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_project_tokens_project_id", "project_tokens", ["project_id"])
    op.create_index(
        "ix_project_tokens_created_by_user_id",
        "project_tokens",
        ["created_by_user_id"],
    )
    op.create_unique_constraint(
        "uq_project_tokens_token_hash", "project_tokens", ["token_hash"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_project_tokens_token_hash", "project_tokens", type_="unique")
    op.drop_index("ix_project_tokens_created_by_user_id", table_name="project_tokens")
    op.drop_index("ix_project_tokens_project_id", table_name="project_tokens")
    op.drop_table("project_tokens")
