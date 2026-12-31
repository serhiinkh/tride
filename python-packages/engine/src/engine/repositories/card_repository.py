from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import array, insert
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

    def list_current(self, project_id: UUID, card_ids: Iterable[UUID]) -> list[Card]:
        """Without those of archived files."""
        ids = list(set(card_ids))
        if not ids:
            return []
        return list(
            self._s.scalars(
                select(Card)
                .outerjoin(File, File.id == Card.file_id)
                .where(Card.id.in_(ids), Card.project_id == project_id, File.archived_at.is_(None))
            )
        )

    def lock_connections(self, project_id: UUID) -> None:
        """Until the commit, only one worker changes what Tride finds about this project's
        documents. They share many cards and would otherwise wait for each other forever."""
        key = func.hashtextextended(f"cards:{project_id}", 0)
        self._s.execute(select(func.pg_advisory_xact_lock(key)))

    def find(self, card_id: UUID) -> Card | None:
        """From any project, for the worker."""
        return self._s.scalar(select(Card).where(Card.id == card_id))

    def set_compared(self, card_id: UUID, content_hash: str | None) -> None:
        self._s.execute(
            update(Card)
            .where(Card.id == card_id)
            .values(compared_hash=content_hash, updated_at=Card.updated_at)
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

    def list_by_files(self, project_id: UUID, file_ids: Iterable[UUID]) -> list[Card]:
        ids = list(set(file_ids))
        if not ids:
            return []
        return list(
            self._s.scalars(
                select(Card).where(Card.file_id.in_(ids), Card.project_id == project_id)
            )
        )

    def list_by_chunks(
        self, project_id: UUID, file_ids: Iterable[UUID], chunk_ids: Iterable[UUID]
    ) -> list[Card]:
        """The sections in these chunks."""
        wanted = [str(chunk_id) for chunk_id in chunk_ids]
        if not wanted:
            return []
        return list(
            self._s.scalars(
                select(Card).where(
                    Card.project_id == project_id,
                    Card.file_id.in_(list(set(file_ids))),
                    Card.chunk_ids.has_any(array(wanted)),
                )
            )
        )

    def owners_of(self, project_id: UUID, names: Iterable[str]) -> dict[str, list[UUID]]:
        """Cards that have these names. Archived files do not count."""
        wanted = set(names)
        if not wanted:
            return {}
        rows = self._s.execute(
            select(Card.id, Card.names)
            .outerjoin(File, File.id == Card.file_id)
            .where(
                Card.project_id == project_id,
                File.archived_at.is_(None),
                Card.names.has_any(array(sorted(wanted))),
            )
        )
        owners: dict[str, list[UUID]] = {}
        for card_id, own_names in rows:
            for name in wanted.intersection(own_names):
                owners.setdefault(name, []).append(card_id)
        return owners

    def ids_that_mention(self, project_id: UUID, names: Iterable[str]) -> list[UUID]:
        wanted = sorted(set(names))
        if not wanted:
            return []
        return list(
            self._s.scalars(
                select(Card.id).where(
                    Card.project_id == project_id, Card.mentions.has_any(array(wanted))
                )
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

    def connections_touching(
        self,
        card_ids: Iterable[UUID],
        kinds: Iterable[str] | None = None,
        *,
        last_kinds: Iterable[str] = (),
        limit: int | None = None,
    ) -> list[CardConnection]:
        """Those that are still true, in both directions. With a `limit`, those of `last_kinds`
        are left out first."""
        ids = list(card_ids)
        if not ids:
            return []
        query = select(CardConnection).where(
            or_(CardConnection.from_card_id.in_(ids), CardConnection.to_card_id.in_(ids)),
            CardConnection.ended_at.is_(None),
        )
        if kinds is not None:
            query = query.where(CardConnection.kind.in_(list(kinds)))
        if limit is not None:
            query = query.order_by(
                CardConnection.kind.in_(list(last_kinds)),
                CardConnection.from_card_id,
                CardConnection.to_card_id,
                CardConnection.kind,
            ).limit(limit)
        return list(self._s.scalars(query))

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
