from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from engine.models.base import Base, now_column
from engine.models.store_file import StoreFile


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_id: Mapped[UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_file_id: Mapped[UUID] = mapped_column(
        ForeignKey("store_files.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', content)", persisted=True),
    )
    # The migrations create it with a fixed size, which the database then owns. Search can use
    # vectors of another model instead, see `EmbeddingSet`.
    embedding: Mapped[list[float] | None] = mapped_column(Vector())
    page_no: Mapped[int | None] = mapped_column(Integer)
    token_count: Mapped[int | None] = mapped_column(Integer)
    # Set when the text is a note on the file and not part of it.
    file_note_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("file_notes.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = now_column()

    store_file: Mapped[StoreFile] = relationship(back_populates="chunks")

    @property
    def file_id(self) -> UUID:
        return self.store_file.file_id
