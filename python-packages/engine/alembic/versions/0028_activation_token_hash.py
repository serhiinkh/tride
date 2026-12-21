"""Store activation tokens hashed (security review S-6).

Adds `users.activation_token_hash`, backfills it with the SHA-256 hex digest of
any pending plaintext token, then clears the plaintext. The digest must match
`engine.auth.activation.hash_activation_token`.

`users.activation_token` is kept (additive-only evolution) and documented as
deprecated. Clearing its values is a deliberate security scrub: an older app
version rolled back onto this schema cannot activate invitations issued before
this migration, so those links must be re-issued after a rollback.
"""

from alembic import op
import sqlalchemy as sa

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("activation_token_hash", sa.String(64), nullable=True))
    op.execute(
        "CREATE UNIQUE INDEX uq_users_activation_token_hash "
        "ON users (activation_token_hash) WHERE activation_token_hash IS NOT NULL"
    )
    op.execute(
        "UPDATE users "
        "SET activation_token_hash = encode(sha256(convert_to(activation_token, 'UTF8')), 'hex'), "
        "activation_token = NULL "
        "WHERE activation_token IS NOT NULL"
    )


def downgrade() -> None:
    # Retain additive columns so older application versions remain compatible.
    pass
