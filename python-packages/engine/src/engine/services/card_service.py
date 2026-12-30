"""Saves cards in PostgreSQL and keeps the graph the same. Sources such as Jira use it."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import asdict, dataclass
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


@dataclass(frozen=True)
class Link:
    from_card_id: UUID
    to_card_id: UUID
    kind: str
    found_by: str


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

        if draft.connections is None:
            self._update_graph(card.id)
            return card.id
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

    def replace_model_links(self, card_id: UUID, links: list[Link], *, asked: set[UUID]) -> None:
        """Replaces what the model said about this card and those in `asked`, in both
        directions. The rest stays. The caller commits."""
        touched = {card_id, *asked}
        # Always in the same order, so two workers cannot wait for each other.
        known = {i for i in sorted(touched) if self._cards.lock(i) is not None}
        if card_id not in known:
            return
        wanted = {
            (link.from_card_id, link.to_card_id, link.kind): link
            for link in links
            if {link.from_card_id, link.to_card_id} <= known
        }
        changed = set()
        for row in self._cards.connections_of(card_id):
            key = (row.from_card_id, row.to_card_id, row.kind)
            if key in wanted:
                del wanted[key]
            elif row.found_by == "model" and {row.from_card_id, row.to_card_id} & asked:
                self._cards.delete_connection(row)
                changed.add(row.from_card_id)
        for link in wanted.values():
            self._cards.add_connection(CardConnection(**asdict(link)))
            changed.add(link.from_card_id)
        self._session.flush()
        for changed_id in sorted(changed):
            self._update_graph(changed_id)

    def link_mentions(
        self, project_id: UUID, card_ids: Iterable[UUID], *, names: Iterable[str]
    ) -> None:
        """Connects these cards, and all that use one of `names`, with the cards their texts
        name. Pass the names that were added or removed. The caller commits.

        A name that several cards have, such as README.md, says nothing."""
        sources = {*card_ids, *self._cards.ids_that_mention(project_id, names)}
        cards = [card for i in sorted(sources) if (card := self._cards.lock(i)) is not None]
        owners = self._cards.owners_of(project_id, {m for card in cards for m in card.mentions})
        for card in cards:
            wanted = {ids[0] for m in card.mentions if len(ids := owners.get(m, [])) == 1}
            wanted.discard(card.id)
            changed = False
            for row in self._cards.connections_from(card.id):
                if (row.kind, row.found_by) != ("mentions", "source"):
                    continue
                if row.to_card_id in wanted:
                    wanted.remove(row.to_card_id)
                else:
                    self._cards.delete_connection(row)
                    changed = True
            for target in sorted(wanted):
                self._cards.add_connection(
                    CardConnection(
                        from_card_id=card.id, to_card_id=target, kind="mentions", found_by="source"
                    )
                )
                changed = True
            if changed:
                self._session.flush()
                self._update_graph(card.id)

    def remove_from_graph(self, card_ids: Iterable[UUID]) -> None:
        """For cards that PostgreSQL deleted together with their file. Call it after the
        deletion and before the commit."""
        for card_id in card_ids:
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
