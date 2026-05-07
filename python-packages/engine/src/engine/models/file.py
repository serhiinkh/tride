from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base, now_column


class File(Base):
    __tablename__ = "files"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # NULL = file lives at the project root. ON DELETE CASCADE so deleting a
    # folder takes its files with it (and onward to attachments + chunks via
    # the existing FK chain).
    folder_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("folders.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # Denormalized folder path so chat citations (and any other read-side
    # consumer) carry folder context without a join. Always leading + trailing
    # slash; root is "/". Updated transactionally on folder rename.
    folder_path: Mapped[str] = mapped_column(Text, nullable=False, default="/")
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    created_at: Mapped[datetime] = now_column()

    __table_args__ = (UniqueConstraint("project_id", "sha256", name="uq_files_project_sha"),)
