from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from engine.cards import Decision


class CardDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source: str
    external_id: str
    kind: str
    file_id: UUID | None
    title: str
    summary: str
    url: str | None
    status: str | None
    decisions: list[Decision]
    happened_at: datetime | None
    updated_at: datetime


class ConnectedCardDTO(BaseModel):
    """`outgoing` means that `from_card_id` says it about `card`, for example "replaces"."""

    card: CardDTO
    kind: str
    found_by: str
    outgoing: bool
    from_card_id: UUID
    step: int
