from datetime import datetime
from uuid import UUID

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base, now_column


class ProjectBrief(Base):
    """LLM-written orientation for a project's empty chat.

    One row per project. `fingerprint` hashes the ready files and their
    summaries that the brief was generated from, so the API regenerates it
    only when that set changes.
    """

    __tablename__ = "project_briefs"

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    # Null when the brief predates titles or the model returned no usable one.
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    overview: Mapped[str] = mapped_column(Text, nullable=False)
    questions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    generated_at: Mapped[datetime] = now_column()
