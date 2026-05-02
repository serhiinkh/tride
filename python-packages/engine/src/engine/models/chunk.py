from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from engine.config import get_settings
from engine.models.base import Base, now_column
from engine.models.vector_store_file import VectorStoreFile


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    vector_store_id: Mapped[UUID] = mapped_column(
        ForeignKey("vector_stores.id", ondelete="CASCADE"), nullable=False, index=True
    )
    vector_store_file_id: Mapped[UUID] = mapped_column(
        ForeignKey("vector_store_files.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', content)", persisted=True),
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(get_settings().embedding_dim))
    page_no: Mapped[int | None] = mapped_column(Integer)
    token_count: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = now_column()

    vector_store_file: Mapped[VectorStoreFile] = relationship(back_populates="chunks")
