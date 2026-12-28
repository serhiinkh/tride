"""Tell the approvals of one agent apart

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-28

Additive. Tokens of one approval share a grant_id, also after they are renewed. NULL means
the token was issued before this.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0037"
down_revision: Union[str, None] = "0036"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("oauth_access_tokens", sa.Column("grant_id", sa.Uuid(), nullable=True))
    op.add_column("oauth_refresh_tokens", sa.Column("grant_id", sa.Uuid(), nullable=True))
    op.add_column(
        "oauth_refresh_tokens",
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("oauth_refresh_tokens", "granted_at")
    op.drop_column("oauth_refresh_tokens", "grant_id")
    op.drop_column("oauth_access_tokens", "grant_id")
