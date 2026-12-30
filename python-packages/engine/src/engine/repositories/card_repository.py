from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.models import Card, CardConnection, CardReader


class CardRepository:
    """A session with a reader gets only the cards that this person may see (`readers.py`)."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, project_id: UUID, card_id: UUID) -> Card | None:
        return self._s.scalar(select(Card).where(Card.id == card_id, Card.project_id == project_id))

    def list_by_ids(self, project_id: UUID, card_ids: Iterable[UUID]) -> list[Card]:
        ids = list(set(card_ids))
        if not ids:
            return []
        return list(
            self._s.scalars(select(Card).where(Card.id.in_(ids), Card.project_id == project_id))
        )

    def lock(self, card_id: UUID) -> Card | None:
        """The newest state, and nobody changes it until the commit."""
        return self._s.scalar(
            select(Card)
            .where(Card.id == card_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def lock_by_source(self, project_id: UUID, source: str, external_id: str) -> Card | None:
        """Makes the row first when it is missing, so two workers cannot both add it."""
        return self._s.scalar(
            select(Card)
            .where(
                Card.project_id == project_id,
                Card.source == source,
                Card.external_id == external_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def add_if_missing(self, card: dict) -> None:
        self._s.execute(insert(Card).values(card).on_conflict_do_nothing("uq_cards_source"))

    def delete(self, card: Card) -> None:
        self._s.delete(card)

    def ids_after(self, project_id: UUID, after: UUID | None, limit: int) -> list[UUID]:
        query = select(Card.id).where(Card.project_id == project_id).order_by(Card.id)
        if after is not None:
            query = query.where(Card.id > after)
        return list(self._s.scalars(query.limit(limit)))

    def connections_from(self, card_id: UUID) -> list[CardConnection]:
        return list(
            self._s.scalars(
                select(CardConnection)
                .where(CardConnection.from_card_id == card_id)
                .order_by(CardConnection.to_card_id, CardConnection.kind)
            )
        )

    def replace_connections(self, card_id: UUID, rows: list[CardConnection]) -> None:
        self._s.execute(delete(CardConnection).where(CardConnection.from_card_id == card_id))
        self._s.add_all(rows)
        self._s.flush()

    def replace_readers(self, card_id: UUID, user_ids: Iterable[UUID], now: datetime) -> None:
        self._s.execute(delete(CardReader).where(CardReader.card_id == card_id))
        self._s.add_all(
            CardReader(card_id=card_id, user_id=user_id, checked_at=now)
            for user_id in set(user_ids)
        )
        self._s.flush()
