from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Enum, ForeignKey, Text, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base, now_column

# Mirror the StoreFileStatus pattern — Postgres ENUM created in migration.
ChatMessageRole = Enum("user", "assistant", name="chat_message_role")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    chat_id: Mapped[UUID] = mapped_column(
        ForeignKey("chats.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(ChatMessageRole, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="completed", server_default="completed"
    )
    # Snapshot of the chunks shown to the LLM at write time. Null for user
    # messages. Schema is a list of {chunk_id, file_id, store_file_id, content,
    # page_no, score, filename}; see CitationDTO.
    citations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    # Replay log of the agent's tool calls + one-line summaries that
    # produced this assistant message. Null on user messages and on
    # legacy assistant messages predating the agent. Schema:
    # [{id, name, arguments, summary}].
    tool_events: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = now_column()
