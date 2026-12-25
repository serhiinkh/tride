from datetime import datetime

from sqlalchemy import CheckConstraint, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base, now_column


class EmbeddingState(Base):
    """The embedding model that made the vectors in `chunks`. A single row,
    because vectors of different models cannot be compared (D-033)."""

    __tablename__ = "embedding_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_embedding_state_single_row"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False, default=1)
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    recorded_at: Mapped[datetime] = now_column()
