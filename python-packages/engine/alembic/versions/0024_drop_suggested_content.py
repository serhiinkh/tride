"""drop suggested_updates.suggested_content

Revision ID: 0024
Revises: 0023
Create Date: 2026-06-09

The `suggested_content` column held full-file replacements as an alternative
to `patch`. It was redundant — `patch` already expresses any change a full
replacement can — and the dual-field design was a foot-gun for agents (an
agent could file a partial replacement thinking it was a description, and
the apply path would overwrite the entire file). Going forward all suggested
updates are unified diffs in `patch`.

Existing open rows that only have `suggested_content` set become
non-appliable. The data is dropped, not migrated to a synthetic patch,
because: (a) we'd need the original file content from the time of creation
to compute a useful diff, and (b) those rows haven't been applied by the
reviewer for some reason — letting them fail loudly on next apply is
acceptable.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0024"
down_revision: Union[str, None] = "0023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column("suggested_updates", "suggested_content")


def downgrade() -> None:
    op.add_column(
        "suggested_updates",
        sa.Column("suggested_content", sa.Text(), nullable=True),
    )
