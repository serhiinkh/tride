"""The form of a card, before it is saved."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Raise it when cards get a new form.
CARD_FORMAT = 1

CardKind = Literal["ticket", "thread", "document", "section"]
ConnectionKind = Literal[
    "mentions",
    "part_of",
    "blocks",
    "decides",
    "carries_out",
    "replaces",
    "makes_outdated",
    "caused_by",
    "same_subject",
]


class _Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Named(_Form):
    """A person or place. `key` is its id at the source, because names change and repeat."""

    key: str = Field(min_length=1, max_length=512)
    name: str = Field(min_length=1, max_length=512)


class Decision(_Form):
    text: str = Field(min_length=1)
    decided_on: date | None = None
    decided_by: str | None = None
    # A later decision took its place.
    replaced: bool = False


class Connection(_Form):
    to_card_id: UUID
    kind: ConnectionKind
    found_by: Literal["source", "model"]
    happened_at: datetime | None = None
    ended_at: datetime | None = None


class NamedLink(_Form):
    """To another card by its name, because it may not be saved yet."""

    name: str = Field(min_length=1)
    kind: ConnectionKind


class CardDraft(_Form):
    source: str = Field(min_length=1, max_length=64)
    external_id: str = Field(min_length=1, max_length=512)
    kind: CardKind
    title: str = Field(min_length=1)
    summary: str
    file_id: UUID | None = None
    ticket_source_id: UUID | None = None
    url: str | None = None
    status: str | None = Field(default=None, max_length=128)
    place: Named | None = None
    people: list[Named] = []
    topics: list[str] = []
    exact_words: list[str] = []
    decisions: list[Decision] = []
    names: list[str] = []
    mentions: list[str] = []
    links: list[NamedLink] = []
    chunk_ids: list[str] = []
    content_hash: str | None = None
    happened_at: datetime | None = None
    date_precision: Literal["year", "month", "day"] | None = None
    # None keeps the saved ones.
    connections: list[Connection] | None = None

    @model_validator(mode="after")
    def _documents_have_a_file(self) -> "CardDraft":
        # Readers of a document come from its file, those of the others from `card_readers`.
        if (self.file_id is not None) != (self.kind in ("document", "section")):
            raise ValueError("a document or section needs a file, other cards have none")
        return self
