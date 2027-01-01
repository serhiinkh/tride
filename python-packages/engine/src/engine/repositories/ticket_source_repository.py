from collections.abc import Iterable, Iterator
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.models import Card, CardReader, ConnectedAccount, ProjectMember, TicketSource

# Access ends 7 days after the saved time, so an older time can only end it earlier.
_CHECKED_AGAIN_AFTER = timedelta(days=1)


def _batches(ids: Iterable[UUID]) -> Iterator[list[UUID]]:
    """PostgreSQL takes at most 65,535 values in one statement."""
    waiting = sorted(ids)
    for start in range(0, len(waiting), 10_000):
        yield waiting[start : start + 10_000]


class TicketSourceRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add_if_missing(self, values: dict) -> bool:
        """False when the project reads it already."""
        added = self._s.execute(
            insert(TicketSource)
            .values(values)
            .on_conflict_do_nothing("uq_ticket_sources")
            .returning(TicketSource.id)
        )
        return added.first() is not None

    def get(self, project_id: UUID, source_id: UUID) -> TicketSource | None:
        return self._s.scalar(
            select(TicketSource).where(
                TicketSource.id == source_id, TicketSource.project_id == project_id
            )
        )

    def lock(self, source_id: UUID) -> TicketSource | None:
        return self._s.scalar(
            select(TicketSource)
            .where(TicketSource.id == source_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def delete(self, source: TicketSource) -> None:
        self._s.delete(source)

    def list_by_project(self, project_id: UUID, provider: str) -> list[TicketSource]:
        return list(
            self._s.scalars(
                select(TicketSource)
                .where(TicketSource.project_id == project_id, TicketSource.provider == provider)
                .order_by(TicketSource.name, TicketSource.id)
            )
        )

    def lock_due(self, provider: str, now: datetime) -> list[TicketSource]:
        return list(
            self._s.scalars(
                select(TicketSource)
                .where(TicketSource.provider == provider, TicketSource.next_sync_at <= now)
                .with_for_update(skip_locked=True)
            )
        )

    def ids_of_member(self, provider: str, user_id: UUID) -> list[UUID]:
        """In every project that this person is a member of."""
        projects = select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
        return list(
            self._s.scalars(
                select(TicketSource.id).where(
                    TicketSource.provider == provider, TicketSource.project_id.in_(projects)
                )
            )
        )

    def members_with_account(self, source: TicketSource, client_id: str) -> list[UUID]:
        """Members whose account works with this client of the app."""
        return list(
            self._s.scalars(
                select(ConnectedAccount.user_id)
                .join(ProjectMember, ProjectMember.user_id == ConnectedAccount.user_id)
                .where(
                    ProjectMember.project_id == source.project_id,
                    ConnectedAccount.provider == source.provider,
                    ConnectedAccount.client_id == client_id,
                    ConnectedAccount.last_error.is_(None),
                )
            )
        )

    def count_visible(self, project_id: UUID) -> dict[UUID, int]:
        """Tickets of each source that the reader of this session may see."""
        rows = self._s.execute(
            select(Card.ticket_source_id, func.count())
            .where(Card.project_id == project_id, Card.ticket_source_id.is_not(None))
            .group_by(Card.ticket_source_id)
        )
        return dict(rows.tuples().all())

    def list_visible(self, source: TicketSource, *, limit: int, offset: int) -> list[Card]:
        """The newest first."""
        return list(
            self._s.scalars(
                select(Card)
                .where(Card.ticket_source_id == source.id)
                .order_by(Card.happened_at.desc().nulls_last(), Card.id)
                .limit(limit)
                .offset(offset)
            )
        )

    def card_ids(self, source_id: UUID) -> dict[str, UUID]:
        """By their id at the source."""
        rows = self._s.execute(
            select(Card.external_id, Card.id).where(Card.ticket_source_id == source_id)
        )
        return dict(rows.tuples().all())

    def replace_seen(
        self, source_id: UUID, user_id: UUID, card_ids: Iterable[UUID], now: datetime
    ) -> None:
        """Everything of this source that the person can see now. Writes only what changed, and
        the time once a day, because a company can have millions of these rows."""
        rows = self._s.execute(
            select(CardReader.card_id, CardReader.checked_at)
            .join(Card, Card.id == CardReader.card_id)
            .where(Card.ticket_source_id == source_id, CardReader.user_id == user_id)
        )
        before = dict(rows.tuples().all())
        seen = set(card_ids)
        for ids in _batches(before.keys() - seen):
            self._s.execute(
                delete(CardReader).where(CardReader.user_id == user_id, CardReader.card_id.in_(ids))
            )
        old = [i for i in seen & before.keys() if before[i] <= now - _CHECKED_AGAIN_AFTER]
        for ids in _batches(old):
            self._s.execute(
                update(CardReader)
                .where(CardReader.user_id == user_id, CardReader.card_id.in_(ids))
                .values(checked_at=now)
            )
        if new := seen - before.keys():
            self._s.execute(
                insert(CardReader),
                [{"card_id": i, "user_id": user_id, "checked_at": now} for i in new],
            )

    def forget_seen(self, provider: str, user_id: UUID) -> None:
        """This person sees no ticket of the provider any more, in any project."""
        self._s.execute(
            delete(CardReader).where(
                CardReader.user_id == user_id,
                CardReader.card_id.in_(
                    select(Card.id)
                    .join(TicketSource, TicketSource.id == Card.ticket_source_id)
                    .where(TicketSource.provider == provider)
                ),
            )
        )

    def unseen_cards(
        self, source_id: UUID, *, seen_after: datetime, before: datetime
    ) -> list[UUID]:
        """Cards from before a time that nobody could open since another."""
        return list(
            self._s.scalars(
                select(Card.id).where(
                    Card.ticket_source_id == source_id,
                    Card.created_at < before,
                    ~exists().where(
                        CardReader.card_id == Card.id, CardReader.checked_at > seen_after
                    ),
                )
            )
        )
