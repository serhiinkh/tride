"""invitation tokens + nullable password_hash

Revision ID: 0004
Revises: 0003
Create Date: 2026-05-02

A user can now exist without a password (pending an admin invitation). The
admin's project-member invite creates a row with `password_hash = NULL` and an
`activation_token`. The invitee follows the activation link, sets a password,
and `activated_at` is stamped. Until then `login` rejects them.

Existing rows (the bootstrap admin and anyone the previous flow created) are
backfilled with `activated_at = created_at` so they keep working.

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=True)
    op.add_column(
        "users", sa.Column("activation_token", sa.String(64), nullable=True)
    )
    op.add_column(
        "users",
        sa.Column("activation_token_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users", sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Partial unique index so multiple NULL tokens are allowed but live tokens are unique.
    op.execute(
        "CREATE UNIQUE INDEX uq_users_activation_token "
        "ON users (activation_token) WHERE activation_token IS NOT NULL"
    )
    # Existing users predate the activation flow — treat them as already activated.
    op.execute("UPDATE users SET activated_at = created_at WHERE activated_at IS NULL")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_users_activation_token")
    op.drop_column("users", "activated_at")
    op.drop_column("users", "activation_token_expires_at")
    op.drop_column("users", "activation_token")
    # Best-effort: reject the downgrade if any password_hash is NULL since the
    # NOT NULL constraint can't be added otherwise.
    op.execute("DELETE FROM users WHERE password_hash IS NULL")
    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=False)
