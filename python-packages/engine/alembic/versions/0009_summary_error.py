"""store_files.summary_error for distinguishing failed vs never-attempted summaries

Revision ID: 0009
Revises: 0008
Create Date: 2026-05-10

`summary` and `label` were treated as best-effort metadata: parse failures
were logged silently and the row was left with both columns NULL. From SQL
that was indistinguishable from "this file was uploaded before we added
summarization" — operators couldn't tell which files needed retry vs.
which simply pre-dated the feature.

This adds `summary_error` so the three states are queryable:

| summary | summary_error | meaning                  |
|---------|---------------|--------------------------|
| set     | NULL          | success                  |
| NULL    | set           | tried, parser/LLM failed |
| NULL    | NULL          | never attempted          |

The backfill CLI grows a `--retry-failed` mode that targets only the
middle row.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("store_files", sa.Column("summary_error", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("store_files", "summary_error")
