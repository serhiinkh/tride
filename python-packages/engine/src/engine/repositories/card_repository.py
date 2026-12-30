import json
from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, Text, cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.orm import Session

from engine.models import Card, CardConnection, CardReader, File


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
        """Two workers can save the same card at once."""
        self._s.execute(insert(Card).values(card).on_conflict_do_nothing("uq_cards_source"))

    def delete(self, card: Card) -> None:
        self._s.delete(card)

    def ids_after(self, project_id: UUID, after: UUID | None, limit: int) -> list[UUID]:
        query = select(Card.id).where(Card.project_id == project_id).order_by(Card.id)
        if after is not None:
            query = query.where(Card.id > after)
        return list(self._s.scalars(query.limit(limit)))

    def list_by_files(self, project_id: UUID, file_ids: Iterable[UUID]) -> list[Card]:
        ids = list(set(file_ids))
        if not ids:
            return []
        return list(
            self._s.scalars(
                select(Card).where(Card.file_id.in_(ids), Card.project_id == project_id)
            )
        )

    def documents_named(self, project_id: UUID, names: Iterable[str]) -> list[Card]:
        """`names` are lowercase."""
        return self._documents(project_id, func.lower(Card.title).in_(list(names)))

    def documents_with_word(self, project_id: UUID, word: str) -> list[Card]:
        """Documents with exactly this entry in `exact_words`. `word` is lowercase."""
        entry = json.dumps(word, ensure_ascii=False)
        words = func.lower(cast(cast(Card.exact_words, JSONB), Text))
        return self._documents(project_id, words.contains(entry, autoescape=True))

    def _documents(self, project_id: UUID, condition: ColumnElement[bool]) -> list[Card]:
        return list(
            self._s.scalars(
                select(Card)
                .join(File, File.id == Card.file_id)
                .where(Card.project_id == project_id, File.archived_at.is_(None), condition)
                .order_by(Card.id)
            )
        )

    def connections_of(self, card_id: UUID) -> list[CardConnection]:
        """In both directions."""
        return list(
            self._s.scalars(
                select(CardConnection)
                .where(
                    or_(
                        CardConnection.from_card_id == card_id,
                        CardConnection.to_card_id == card_id,
                    )
                )
                .execution_options(populate_existing=True)
            )
        )

    def add_connection(self, row: CardConnection) -> None:
        self._s.add(row)

    def delete_connection(self, row: CardConnection) -> None:
        self._s.delete(row)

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
