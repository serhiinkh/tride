from datetime import datetime
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base


class TicketText(Base):
    """The text of a ticket's card. Comments are not saved, only a summary made from them. Its
    readers are those of the card."""

    __tablename__ = "ticket_texts"

    card_id: Mapped[UUID] = mapped_column(
        ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    # Of the description and comments that the summary should be about. None for a ticket
    # with only a title, which gets no summary.
    discussion_hash: Mapped[str | None] = mapped_column(String(64))
    summary_hash: Mapped[str | None] = mapped_column(String(64))
    summary_tries: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    # Of everything that search should find. Different from `indexed_hash` until it does.
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    indexed_hash: Mapped[str | None] = mapped_column(String(64))
    # Until then only one worker prepares this ticket.
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TicketChunk(Base):
    """A part of a ticket's text for search. Chunks of files have a table of their own, because
    other people can read them."""

    __tablename__ = "ticket_chunks"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    card_id: Mapped[UUID] = mapped_column(
        ForeignKey("cards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # The migration gives it the size of `chunks.embedding`. See `EmbeddingSet`.
    embedding: Mapped[list[float] | None] = mapped_column(Vector())
