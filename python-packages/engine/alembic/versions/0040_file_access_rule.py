"""Show connected files only to people who can open them at the provider

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-29

Additive. Also clears saved project introductions that could repeat text from connected
files. Tride writes them again from uploaded files when someone opens the project.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0040"
down_revision: Union[str, None] = "0039"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("connected_sources", sa.Column("taken_over_at", sa.DateTime(timezone=True)))
    op.execute(
        "DELETE FROM project_briefs WHERE project_id IN "
        "(SELECT project_id FROM files WHERE source_type <> 'direct_upload')"
    )


def downgrade() -> None:
    op.drop_column("connected_sources", "taken_over_at")
