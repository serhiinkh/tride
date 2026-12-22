"""Record who changed or decided what in a project."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_changes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.BigInteger(), nullable=False),
        # No foreign keys to files or suggested_updates: the record outlives both.
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(512), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("via", sa.String(16), nullable=False),
        sa.Column(
            "actor_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_name", sa.String(255), nullable=True),
        sa.Column("client_id", sa.String(64), nullable=True),
        sa.Column("client_name", sa.String(255), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("suggested_update_id", sa.Uuid(), nullable=True),
        sa.Column("proposal_title", sa.String(255), nullable=True),
        sa.Column("proposal_rationale", sa.Text(), nullable=True),
        sa.Column(
            "proposed_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("proposed_by_name", sa.String(255), nullable=True),
        sa.Column("proposed_client_id", sa.String(64), nullable=True),
        sa.Column("proposed_client_name", sa.String(255), nullable=True),
        sa.Column("before_sha256", sa.String(64), nullable=True),
        sa.Column("after_sha256", sa.String(64), nullable=True),
        sa.Column("version_key", sa.String(512), nullable=True),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("project_id", "number", name="uq_project_changes_number"),
    )
    op.create_index(
        "ix_project_changes_file", "project_changes", ["project_id", "file_id", "number"]
    )


def downgrade() -> None:
    # Additive evolution: retain history for compatibility with newer versions.
    pass
