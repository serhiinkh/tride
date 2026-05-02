from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from engine.models.base import Base, now_column

if TYPE_CHECKING:
    from engine.models.chunk import Chunk


VsfStatus = Enum("in_progress", "completed", "failed", name="vsf_status")


class VectorStoreFile(Base):
    __tablename__ = "vector_store_files"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    vector_store_id: Mapped[UUID] = mapped_column(
        ForeignKey("vector_stores.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_id: Mapped[UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(VsfStatus, nullable=False, default="in_progress")
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    chunking_strategy: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    pending_chunk_count: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = now_column()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="vector_store_file", cascade="all, delete-orphan", passive_deletes=True
    )
