from datetime import datetime
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    SmallInteger,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base, now_column


class EmbeddingSet(Base):
    """The vectors that one embedding model made. Vectors of different models cannot be compared,
    so a search uses only one set."""

    __tablename__ = "embedding_sets"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    # None when it was recorded by a version that did not save it.
    provider: Mapped[str | None] = mapped_column(String(50))
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    # True for the one set that is saved in `chunks.embedding` and `ticket_chunks.embedding`.
    in_columns: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    created_at: Mapped[datetime] = now_column()


class EmbeddingState(Base):
    """Which set search uses, and which one is being prepared. A single row, because the model is
    the same for the whole installation (D-033)."""

    __tablename__ = "embedding_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_embedding_state_single_row"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False, default=1)
    # Always the model of the vectors in `chunks.embedding`, also when search uses another set.
    # Version 0.6.0 and older only know this one.
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    recorded_at: Mapped[datetime] = now_column()
    # None means the set in the columns.
    active_set_id: Mapped[int | None] = mapped_column(ForeignKey("embedding_sets.id"))
    next_set_id: Mapped[int | None] = mapped_column(ForeignKey("embedding_sets.id"))
    # Goes up with every job, so a job that is delivered twice does not go on twice.
    step: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    # For the time that is left: when the work began, and how many texts were ready then.
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_with: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)


class ChunkVector(Base):
    """A vector of a chunk in a set that is not in the columns. Always join the chunk, because
    the rules in `readers.py` hide chunks and not their vectors."""

    __tablename__ = "chunk_vectors"

    set_id: Mapped[int] = mapped_column(
        ForeignKey("embedding_sets.id", ondelete="CASCADE"), primary_key=True
    )
    chunk_id: Mapped[UUID] = mapped_column(
        ForeignKey("chunks.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(), nullable=False)


class TicketChunkVector(Base):
    """The same for a part of a ticket."""

    __tablename__ = "ticket_chunk_vectors"

    set_id: Mapped[int] = mapped_column(
        ForeignKey("embedding_sets.id", ondelete="CASCADE"), primary_key=True
    )
    chunk_id: Mapped[UUID] = mapped_column(
        ForeignKey("ticket_chunks.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(), nullable=False)
