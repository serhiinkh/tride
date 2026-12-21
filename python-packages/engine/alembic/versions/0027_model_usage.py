"""Add the content-free model usage ledger."""

from alembic import op
import sqlalchemy as sa

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_usage",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("trace_id", sa.String(128), nullable=True),
        sa.Column("operation", sa.String(64), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column("route", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_type", sa.String(128), nullable=True),
        sa.Column("error_status", sa.Integer(), nullable=True),
        *[
            sa.Column(name, sa.BigInteger(), nullable=True)
            for name in (
                "input_tokens",
                "output_tokens",
                "total_tokens",
                "cached_input_tokens",
                "reasoning_tokens",
            )
        ],
        sa.Column("estimated_cost_usd", sa.Numeric(20, 10), nullable=True),
        sa.Column("reported_cost_usd", sa.Numeric(20, 10), nullable=True),
        sa.Column("pricing_version", sa.String(32), nullable=True),
    )
    op.create_index("ix_model_usage_project_started", "model_usage", ["project_id", "started_at"])


def downgrade() -> None:
    # Retain this additive ledger for compatibility with newer application versions.
    pass
