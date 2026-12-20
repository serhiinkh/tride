"""Add optional avatar versions for separate user and project assets."""

from alembic import op
import sqlalchemy as sa

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("avatar_version", sa.String(32), nullable=True))
    op.add_column("users", sa.Column("avatar_version", sa.String(32), nullable=True))


def downgrade() -> None:
    # Retain additive columns so older application versions remain compatible.
    pass
