"""Saves cards and what is connected to them. Sources such as Jira use it."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from engine.cards import CARD_FORMAT, CardDraft
from engine.models import CardConnection
from engine.repositories import CardRepository

# Not turned into text for the database.
_AS_THEY_ARE = ("file_id", "ticket_source_id", "happened_at")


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
        values = draft.model_dump(mode="json", exclude={"connections", *_AS_THEY_ARE})
        values |= {
            **{name: getattr(draft, name) for name in _AS_THEY_ARE},
            "format_version": CARD_FORMAT,
        }
        self._cards.add_if_missing({"id": uuid4(), "project_id": project_id, **values})
        card = self._cards.lock_by_source(project_id, draft.source, draft.external_id)
        assert card is not None
        for name, value in values.items():
            setattr(card, name, value)
        self._session.flush()

        if draft.connections is None:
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
        return card.id

    def set_readers(self, card_id: UUID, user_ids: Iterable[UUID]) -> None:
        """Everybody who can open the ticket or thread now. The caller commits."""
        self._cards.replace_readers(card_id, user_ids, datetime.now(timezone.utc))

    def delete(self, card_id: UUID) -> None:
        card = self._cards.lock(card_id)
        if card is not None:
            self._cards.delete(card)
            self._session.flush()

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
        for row in self._cards.connections_of(card_id):
            key = (row.from_card_id, row.to_card_id, row.kind)
            if key in wanted:
                del wanted[key]
            elif row.found_by == "model" and {row.from_card_id, row.to_card_id} & asked:
                self._cards.delete_connection(row)
        for link in wanted.values():
            self._cards.add_connection(CardConnection(**asdict(link)))
        self._session.flush()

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
            target_of = {m: ids[0] for m in card.mentions if len(ids := owners.get(m, [])) == 1}
            linked = {
                (target_of[link["name"]], link["kind"])
                for link in card.links
                if link["name"] in target_of
            }
            # A name in the text adds nothing to "blocks" between the same two.
            with_kind = {target for target, _ in linked}
            wanted = linked | {(t, "mentions") for t in target_of.values() if t not in with_kind}
            wanted = {(target, kind) for target, kind in wanted if target != card.id}
            for row in self._cards.connections_from(card.id):
                if row.found_by != "source" or (row.kind != "mentions" and card.kind != "ticket"):
                    continue
                if (row.to_card_id, row.kind) in wanted:
                    wanted.remove((row.to_card_id, row.kind))
                else:
                    self._cards.delete_connection(row)
            for target, kind in sorted(wanted):
                self._cards.add_connection(
                    CardConnection(
                        from_card_id=card.id, to_card_id=target, kind=kind, found_by="source"
                    )
                )
        self._session.flush()
