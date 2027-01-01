from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base, now_column


class Card(Base):
    """What Tride knows about one ticket, chat thread, document or section of a document. For a
    ticket or thread `summary` is never the text, for a section it is.
    It never combines several sources, because they can have different readers. `file_id` is
    set for a document, which then has the file's readers."""

    __tablename__ = "cards"
    __table_args__ = (
        UniqueConstraint("project_id", "source", "external_id", name="uq_cards_source"),
        Index("ix_cards_names", "names", postgresql_using="gin"),
        Index("ix_cards_mentions", "mentions", postgresql_using="gin"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str] = mapped_column(String(512), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    file_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), index=True
    )
    ticket_source_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ticket_sources.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(String(128))
    # These lists hold the models of `engine/cards.py`.
    place: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    people: Mapped[list[dict[str, Any]]] = mapped_column(JSON, server_default="[]", nullable=False)
    topics: Mapped[list[str]] = mapped_column(JSON, server_default="[]", nullable=False)
    exact_words: Mapped[list[str]] = mapped_column(JSON, server_default="[]", nullable=False)
    decisions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, server_default="[]", nullable=False
    )
    # How texts call this card, such as "proj-12" or "rules.md", and what its own text calls
    # others. Lowercase.
    names: Mapped[list[str]] = mapped_column(JSONB, server_default="[]", nullable=False)
    mentions: Mapped[list[str]] = mapped_column(JSONB, server_default="[]", nullable=False)
    # What the source itself says about others, as {"name", "kind"}. The others can come later, so
    # `CardService.link_mentions` makes the connections. Each name is also in `mentions`.
    links: Mapped[list[dict[str, str]]] = mapped_column(JSON, server_default="[]", nullable=False)
    # Only for sections: the chunks that hold the text.
    chunk_ids: Mapped[list[str]] = mapped_column(JSONB, server_default="[]", nullable=False)
    # Different while the connections of the newest content still have to be looked for.
    content_hash: Mapped[str | None] = mapped_column(String(64))
    compared_hash: Mapped[str | None] = mapped_column(String(64))
    # Which form of the card this is, so that older ones can be found and written again.
    format_version: Mapped[int] = mapped_column(Integer, nullable=False)
    happened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # "year", "month" or "day", as in `document_metadata`.
    date_precision: Mapped[str | None] = mapped_column(String(8))
    created_at: Mapped[datetime] = now_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CardConnection(Base):
    """What one card says about another, such as "replaces". It was found in `from_card`."""

    __tablename__ = "card_connections"
    __table_args__ = (
        CheckConstraint("from_card_id <> to_card_id", name="ck_card_connections_two_cards"),
    )

    from_card_id: Mapped[UUID] = mapped_column(
        ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True
    )
    to_card_id: Mapped[UUID] = mapped_column(
        ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), primary_key=True)
    # "source" when the source itself says so, "model" when a model found it.
    found_by: Mapped[str] = mapped_column(String(16), nullable=False)
    happened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When it stopped being true.
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CardReader(Base):
    """A person who could open the ticket or thread at its source at `checked_at`."""

    __tablename__ = "card_readers"

    card_id: Mapped[UUID] = mapped_column(
        ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
