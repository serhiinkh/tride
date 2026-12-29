from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Index, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base


class Job(Base):
    """A background job that waits, runs, or was given up (`failed_at`). The row is gone once the
    job is done. With Pub/Sub the row only counts the tries and proves that a job exists."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_run_at", "run_at", postgresql_where=text("failed_at IS NULL")),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    task: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    trace_context: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # Counted before each try starts, so one that ends the worker counts too.
    tries: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Not before this time. Pub/Sub has its own pauses.
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Renewed while a worker runs the job. Empty while it waits.
    alive_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When it was handed to Pub/Sub.
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
