from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base, now_column


class ProjectChange(Base):
    """One recorded change or decision. Append-only: rows are never edited,
    except that deleting a file clears `version_key` with the saved content.

    Names are copied so a row still reads correctly after the file, suggestion
    or account is gone. A missing name or reason stays NULL and is never guessed.
    """

    __tablename__ = "project_changes"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_project_changes_number"),
        Index("ix_project_changes_file", "project_id", "file_id", "number"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    # Per-project sequence, allocated under a project lock and committed in order.
    number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Deliberately no foreign key: the record outlives the file.
    file_id: Mapped[UUID] = mapped_column(nullable=False)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)

    # Who made the change or decision, and through what.
    via: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The actor's own words. The proposer's reasoning is `proposal_rationale`.
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Set when the change decides a suggested update.
    suggested_update_id: Mapped[UUID | None] = mapped_column(nullable=True)
    proposal_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    proposal_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    proposed_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    proposed_client_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    proposed_client_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    before_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    after_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Storage key of the saved content this change produced, if any.
    version_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Old and new names or folders for renames and moves.
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = now_column()
