"""BM25 index for keyword search

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-26

Needs PostgreSQL 17 or 18 with pg_textsearch preloaded. The local image does this, and
on Cloud SQL the `cloudsql.enable_pg_textsearch` flag must be on before migrating.
`content_tsv` and its index stay, although search no longer reads them.
"""

from typing import Sequence, Union

from alembic import op


revision: str = "0034"
down_revision: Union[str, None] = "0033"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_textsearch")
    op.execute(
        "CREATE INDEX ix_chunks_content_bm25 ON chunks "
        "USING bm25 (content) WITH (text_config = 'english')"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunks_content_bm25")
    op.execute("DROP EXTENSION IF EXISTS pg_textsearch")
