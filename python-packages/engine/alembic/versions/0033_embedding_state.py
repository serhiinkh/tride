"""Remember which embedding model made the stored vectors."""

from alembic import op
import sqlalchemy as sa

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # One row for the whole install, because the model is one global setting (D-033).
    # It starts empty. The next start of Tride records the model in use.
    op.create_table(
        "embedding_state",
        sa.Column("id", sa.SmallInteger, primary_key=True, autoincrement=False),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column(
            "recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("id = 1", name="ck_embedding_state_single_row"),
    )


def downgrade() -> None:
    # Retain additive tables so older application versions remain compatible.
    pass
