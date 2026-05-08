"""chat_messages.tool_events for replaying agent tool calls

Revision ID: 0008
Revises: 0007
Create Date: 2026-05-08

The chat agent (Phase D) records every tool call + one-line summary it
made while answering. We persist that array on the assistant message so
loading an old chat still shows the "Searching for X / Found N results"
strip — without re-running the (expensive) agent loop.

Nullable: legacy assistant messages (and user messages) leave it NULL.
JSONB so the UI can pull arbitrary tool-event shapes without schema
churn whenever we add a new tool.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("chat_messages", sa.Column("tool_events", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("chat_messages", "tool_events")
