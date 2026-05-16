"""allow duplicate file content

Revision ID: 0015
Revises: 0014
Create Date: 2026-05-16
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0015"
down_revision: Union[str, None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("uq_files_project_sha", "files", type_="unique")


def downgrade() -> None:
    op.create_unique_constraint(
        "uq_files_project_sha",
        "files",
        ["project_id", "sha256"],
    )
