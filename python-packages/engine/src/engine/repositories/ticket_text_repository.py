from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import Double, and_, delete, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.models import (
    Card,
    CardReader,
    ConnectedAccount,
    ProjectMember,
    TicketChunk,
    TicketText,
)
from engine.repositories.chunk_repository import KEEP_SCANNING
from engine.vectors import VectorSet, with_vectors

# The query must name the index, because it is text sent as a parameter.
_BM25_INDEX = "ix_ticket_chunks_content_bm25"


class TicketTextRepository:
    """A session with a reader gets only the tickets that this person may see (`readers.py`)."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, card_id: UUID) -> TicketText | None:
        return self._s.scalar(select(TicketText).where(TicketText.card_id == card_id))

    def lock(self, card_id: UUID) -> TicketText | None:
        return self._s.scalar(
            select(TicketText)
            .where(TicketText.card_id == card_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def add_if_missing(self, values: dict) -> None:
        self._s.execute(insert(TicketText).values(values).on_conflict_do_nothing())

    def ids_with_text(self, source_id: UUID) -> set[UUID]:
        return set(
            self._s.scalars(
                select(TicketText.card_id)
                .join(Card, Card.id == TicketText.card_id)
                .where(Card.ticket_source_id == source_id)
            )
        )

    def lock_not_indexed(self, source_id: UUID, now: datetime, limit: int) -> list[TicketText]:
        return self._lock_waiting(
            source_id, now, limit, TicketText.indexed_hash.is_distinct_from(TicketText.text_hash)
        )

    def lock_not_summarized(
        self, source_id: UUID, now: datetime, limit: int, max_tries: int
    ) -> list[TicketText]:
        return self._lock_waiting(source_id, now, limit, _needs_summary(max_tries))

    def has_waiting(self, source_id: UUID, max_tries: int) -> bool:
        waiting = or_(
            TicketText.indexed_hash.is_distinct_from(TicketText.text_hash),
            _needs_summary(max_tries),
        )
        query = (
            select(TicketText.card_id)
            .join(Card, Card.id == TicketText.card_id)
            .where(Card.ticket_source_id == source_id, waiting)
        )
        return self._s.scalar(query.limit(1)) is not None

    def _lock_waiting(self, source_id, now, limit, condition) -> list[TicketText]:
        return list(
            self._s.scalars(
                select(TicketText)
                .join(Card, Card.id == TicketText.card_id)
                .where(
                    Card.ticket_source_id == source_id,
                    or_(TicketText.claimed_until.is_(None), TicketText.claimed_until < now),
                    condition,
                )
                .order_by(Card.happened_at.desc().nulls_last(), Card.id)
                .limit(limit)
                .with_for_update(of=TicketText, skip_locked=True)
                .execution_options(populate_existing=True)
            )
        )

    def readers_with_account(
        self, card: Card, provider: str, client_id: str, checked_after: datetime
    ) -> list[UUID]:
        """Members who can see the ticket and whose account Tride can ask."""
        return list(
            self._s.scalars(
                select(CardReader.user_id)
                .join(ConnectedAccount, ConnectedAccount.user_id == CardReader.user_id)
                .where(
                    CardReader.card_id == card.id,
                    CardReader.checked_at > checked_after,
                    ConnectedAccount.provider == provider,
                    ConnectedAccount.client_id == client_id,
                    ConnectedAccount.last_error.is_(None),
                    exists().where(
                        ProjectMember.project_id == card.project_id,
                        ProjectMember.user_id == CardReader.user_id,
                    ),
                )
                .order_by(CardReader.checked_at.desc(), CardReader.user_id)
            )
        )

    def replace_chunks(self, card_id: UUID, chunks: Iterable[TicketChunk]) -> None:
        self._s.execute(delete(TicketChunk).where(TicketChunk.card_id == card_id))
        self._s.add_all(chunks)
        self._s.flush()

    def has_chunks(self, project_id: UUID) -> bool:
        query = select(TicketChunk.id).where(TicketChunk.project_id == project_id).limit(1)
        return self._s.scalar(query) is not None

    def list_chunks(self, chunk_ids: Iterable[UUID]) -> list[TicketChunk]:
        ids = list(chunk_ids)
        if not ids:
            return []
        return list(self._s.scalars(select(TicketChunk).where(TicketChunk.id.in_(ids))))

    def nearest(
        self, project_id: UUID, embedding: list[float], limit: int, vectors: VectorSet
    ) -> list[UUID]:
        """Chunks with the closest meaning first."""
        # The index gives a fixed number of results before hidden tickets are left out.
        self._s.execute(KEEP_SCANNING)
        query, column = with_vectors(
            select(TicketChunk.id).where(TicketChunk.project_id == project_id),
            TicketChunk,
            vectors,
        )
        query = query.order_by(column.cosine_distance(embedding)).limit(limit)
        return list(self._s.scalars(query))

    def matching(self, project_id: UUID, query_text: str, limit: int) -> list[UUID]:
        """Chunks with any word of the query, the best BM25 score first."""
        # The extension returns scores as negative numbers, and 0 when no word matches.
        score = TicketChunk.content.op("<@>", return_type=Double)(
            func.to_bm25query(query_text, _BM25_INDEX)
        )
        query = (
            select(TicketChunk.id, score.label("score"))
            .where(TicketChunk.project_id == project_id)
            .order_by(score)
            .limit(limit)
        )
        # As in `PgVectorStore`: otherwise PostgreSQL may not use the index.
        self._s.execute(select(func.set_config("enable_sort", "off", True)))
        rows = self._s.execute(query).all()
        self._s.execute(select(func.set_config("enable_sort", "on", True)))
        return [r.id for r in sorted(rows, key=lambda r: (r.score, r.id)) if r.score < 0]


def _needs_summary(max_tries: int):
    return and_(
        TicketText.discussion_hash.is_not(None),
        TicketText.summary_hash.is_distinct_from(TicketText.discussion_hash),
        TicketText.summary_tries < max_tries,
    )
