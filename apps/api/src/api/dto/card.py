from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from engine.cards import Decision, Named
from engine.document_dates import format_date


class CardDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source: str
    external_id: str
    kind: str
    file_id: UUID | None
    # Only for a section: where its text is.
    chunk_ids: list[UUID]
    place: Named | None
    title: str
    summary: str
    url: str | None
    status: str | None
    decisions: list[Decision]
    happened_at: datetime | None
    date_precision: str | None
    updated_at: datetime

    @property
    def date(self) -> str | None:
        # Jira also gives the time of a change, which only sorting needs.
        if self.happened_at and self.date_precision == "day":
            return f"{self.happened_at:%Y-%m-%d}"
        return format_date(self.happened_at, self.date_precision)


class ConnectedCardDTO(BaseModel):
    """`outgoing` means that `start` says it about `card`, for example "replaces"."""

    start: CardDTO
    card: CardDTO
    kind: str
    found_by: str
    outgoing: bool
    step: int = 1

    @property
    def is_change_of_start(self) -> bool:
        """A later text says that `start` is no longer true, or not completely."""
        return not self.outgoing and self.kind in ("replaces", "makes_outdated")
