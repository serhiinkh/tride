"""Add an optional short title to project briefs."""

from alembic import op
import sqlalchemy as sa

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Null for briefs written before this column. The app shows the project name then.
    op.add_column("project_briefs", sa.Column("title", sa.String(120), nullable=True))


def downgrade() -> None:
    # Retain additive columns so older application versions remain compatible.
    pass
