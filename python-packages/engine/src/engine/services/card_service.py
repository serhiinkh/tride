"""Saves cards in PostgreSQL and keeps the graph the same. Sources such as Jira use it."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from engine.cards import CARD_FORMAT, CardDraft
from engine.graph import get_graph
from engine.models import CardConnection
from engine.queues import get_queue
from engine.repositories import CardRepository

log = logging.getLogger(__name__)

_REBUILD_STEP = 500


class CardService:
    """Only for the worker, whose session has no reader."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._cards = CardRepository(session)

    def save(self, project_id: UUID, draft: CardDraft) -> UUID:
        """Adds the card or replaces it with its connections. The caller commits."""
        values = draft.model_dump(mode="json", exclude={"connections", "file_id", "happened_at"})
        values |= {
            "file_id": draft.file_id,
            "happened_at": draft.happened_at,
            "format_version": CARD_FORMAT,
        }
        self._cards.add_if_missing({"id": uuid4(), "project_id": project_id, **values})
        card = self._cards.lock_by_source(project_id, draft.source, draft.external_id)
        assert card is not None
        for name, value in values.items():
            setattr(card, name, value)
        self._session.flush()

        # A card can be deleted between finding a connection and saving it.
        wanted = {(c.to_card_id, c.kind): c for c in draft.connections if c.to_card_id != card.id}
        known = {row.id for row in self._cards.list_by_ids(project_id, (to for to, _ in wanted))}
        self._cards.replace_connections(
            card.id,
            [
                CardConnection(from_card_id=card.id, **c.model_dump())
                for (to, _), c in wanted.items()
                if to in known
            ],
        )
        self._update_graph(card.id)
        return card.id

    def set_readers(self, card_id: UUID, user_ids: Iterable[UUID]) -> None:
        """Everybody who can open the ticket or thread now. The caller commits."""
        self._cards.replace_readers(card_id, user_ids, datetime.now(timezone.utc))

    def delete(self, card_id: UUID) -> None:
        card = self._cards.lock(card_id)
        if card is not None:
            self._cards.delete(card)
            self._session.flush()
            self._update_graph(card_id)

    def write_to_graph(self, card_id: UUID) -> None:
        """Brings the graph to the saved state of one card, also when the card is gone."""
        graph = get_graph()
        if graph is None:
            return
        # The lock keeps an older state from being written after a newer one.
        card = self._cards.lock(card_id)
        if card is None:
            graph.remove(card_id)
        else:
            graph.write(card, self._cards.connections_from(card_id))
        self._session.commit()

    def rebuild_graph(self, project_id: UUID, after: UUID | None = None) -> None:
        """Writes the cards of a project again, in steps, and then removes what is left over.
        The graph can be used all the time."""
        graph = get_graph()
        if graph is None:
            return
        ids = self._cards.ids_after(project_id, after, _REBUILD_STEP)
        for card_id in ids:
            self.write_to_graph(card_id)
        if len(ids) == _REBUILD_STEP:
            get_queue().enqueue(
                "rebuild_graph_job", {"project_id": str(project_id), "after": str(ids[-1])}
            )
            return
        last: UUID | None = None
        while found := graph.item_ids(project_id, last, _REBUILD_STEP):
            known = {card.id for card in self._cards.list_by_ids(project_id, found)}
            for card_id in found:
                if card_id not in known:
                    self.write_to_graph(card_id)
            last = found[-1]
        log.info("rebuilt the graph of project %s", project_id)

    def _update_graph(self, card_id: UUID) -> None:
        if get_graph() is not None:
            get_queue().enqueue_with(self._session, "graph_card_job", {"card_id": str(card_id)})
