from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base


class SavedModelChoice(Base):
    """A model that an admin chose in Tride. Without a row, the server settings count."""

    __tablename__ = "model_choices"

    # "base" or "decision", as in `model_choice.Role`.
    role: Mapped[str] = mapped_column(String(32), primary_key=True)
    # With its provider, such as `openai/gpt-6-luna`, or "off" for decisions.
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
