"""How exact a document's dates are

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-26

Additive. NULL means the precision is unknown, as for files labeled before this.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0035"
down_revision: Union[str, None] = "0034"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("document_metadata", sa.Column("event_precision", sa.Text(), nullable=True))
    op.add_column("document_metadata", sa.Column("effective_precision", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("document_metadata", "effective_precision")
    op.drop_column("document_metadata", "event_precision")
