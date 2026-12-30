"""What is connected to a text, for one person.

Search results need only direct connections and read them in PostgreSQL, so search does not
depend on the graph database. Longer ways go through the graph. It knows what is connected, not
who may see it. So every step reads the cards it found again in PostgreSQL, where the rule of
`engine/readers.py` hides the others, and the next step starts only from cards that are left.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto.card import CardDTO, ConnectedCardDTO
from engine.graph import get_graph
from engine.models import Card
from engine.repositories import CardRepository

CHANGES = ("replaces", "makes_outdated")
# File names and the same subject say too little to be paid for with every search result.
_FOR_SEARCH = (*CHANGES, "decides", "carries_out", "blocks")


class CardNotFoundError(Exception):
    """Also for a card that this person may not see."""


@dataclass(frozen=True)
class CardGraphService:
    session: Session

    def of_chunks(
        self,
        project_id: UUID,
        chunks: Mapping[UUID, UUID],
        *,
        limit: int = 3,
        only_changes: bool = False,
    ) -> dict[UUID, list[ConnectedCardDTO]]:
        """The most important direct connections of the sections in each chunk. `chunks` maps a
        chunk to its file. With `only_changes` only later texts that change something."""
        if get_graph() is None or not chunks:
            return {}
        starts = CardRepository(self.session).list_by_chunks(project_id, chunks.values(), chunks)
        by_card: dict[UUID, list[ConnectedCardDTO]] = {}
        for found in self._direct(project_id, starts, CHANGES if only_changes else _FOR_SEARCH):
            if found.is_change_of_start or not only_changes:
                by_card.setdefault(found.start.id, []).append(found)
        result: dict[UUID, list[ConnectedCardDTO]] = {}
        for chunk_id in chunks:
            found = [
                connection
                for start in starts
                if str(chunk_id) in start.chunk_ids
                for connection in by_card.get(start.id, [])
            ]
            if found:
                result[chunk_id] = sorted(found, key=_importance)[:limit]
        return result

    def changes_of_file(
        self, project_id: UUID, file_id: UUID, *, limit: int = 10
    ) -> list[ConnectedCardDTO]:
        """Later texts that say something in this file is no longer true."""
        if get_graph() is None:
            return []
        starts = CardRepository(self.session).list_by_files(project_id, [file_id])
        found = self._direct(project_id, starts, CHANGES)
        return sorted((c for c in found if c.is_change_of_start), key=_importance)[:limit]

    def around(
        self, project_id: UUID, file_id: UUID, chunk_id: UUID | None = None, *, steps: int = 1
    ) -> list[ConnectedCardDTO]:
        """Everything within one or two connections of a file or of one chunk of it."""
        cards = CardRepository(self.session)
        if chunk_id is None:
            starts = cards.list_by_files(project_id, [file_id])
        else:
            starts = cards.list_by_chunks(project_id, [file_id], [chunk_id])
        if not starts:
            raise CardNotFoundError(str(chunk_id or file_id))
        found: list[ConnectedCardDTO] = []
        pairs: set[frozenset[UUID]] = set()
        for connection in sorted(self._follow(project_id, starts, steps), key=_importance):
            pair = frozenset((connection.start.id, connection.card.id))
            # A name in the text adds nothing to "replaces" between the same two.
            if connection.kind != "mentions" or pair not in pairs:
                found.append(connection)
                pairs.add(pair)
        return found

    def connected(
        self, project_id: UUID, card_id: UUID, *, steps: int = 1
    ) -> list[ConnectedCardDTO]:
        """Cards within one or two connections. The closest come first."""
        card = CardRepository(self.session).get(project_id, card_id)
        if card is None:
            raise CardNotFoundError(str(card_id))
        return self._follow(project_id, [card], steps)

    def related(self, project_id: UUID, card_id: UUID, *, limit: int = 10) -> list[CardDTO]:
        """Cards about the same topics or by the same people."""
        cards = CardRepository(self.session)
        if cards.get(project_id, card_id) is None:
            raise CardNotFoundError(str(card_id))
        graph = get_graph()
        if graph is None:
            return []
        ids = graph.sharing(project_id, card_id)
        visible = {card.id: card for card in cards.list_current(project_id, ids)}
        return [CardDTO.model_validate(visible[i]) for i in ids if i in visible][:limit]

    def _direct(
        self, project_id: UUID, starts: list[Card], kinds: Iterable[str]
    ) -> list[ConnectedCardDTO]:
        cards = CardRepository(self.session)
        start_by_id = {card.id: card for card in starts}
        rows = cards.connections_touching(start_by_id, kinds)
        ends = {end for row in rows for end in (row.from_card_id, row.to_card_id)}
        visible = {card.id: card for card in cards.list_current(project_id, ends)}
        return [
            ConnectedCardDTO(
                start=CardDTO.model_validate(start_by_id[start_id]),
                card=CardDTO.model_validate(visible[other_id]),
                kind=row.kind,
                found_by=row.found_by,
                outgoing=outgoing,
            )
            for row in rows
            for start_id, other_id, outgoing in (
                (row.from_card_id, row.to_card_id, True),
                (row.to_card_id, row.from_card_id, False),
            )
            if start_id in start_by_id and other_id in visible
        ]

    def _follow(self, project_id: UUID, starts: list[Card], steps: int) -> list[ConnectedCardDTO]:
        graph = get_graph()
        if graph is None:
            return []
        cards = CardRepository(self.session)
        found: list[ConnectedCardDTO] = []
        known = {card.id: CardDTO.model_validate(card) for card in starts}
        current = list(known)
        for step in range(1, min(steps, 2) + 1):
            links = graph.links(project_id, current)
            new = {
                card.id: CardDTO.model_validate(card)
                for card in cards.list_current(project_id, (link.other_id for link in links))
                if card.id not in known
            }
            for link in links:
                # Two sections of the file that was asked about. Say it once.
                inside = step == 1 and link.outgoing and link.other_id in known
                if link.other_id not in new and not inside:
                    continue
                found.append(
                    ConnectedCardDTO(
                        start=known[link.card_id],
                        card=new.get(link.other_id) or known[link.other_id],
                        kind=link.kind,
                        found_by=link.found_by,
                        outgoing=link.outgoing,
                        step=step,
                    )
                )
            known |= new
            current = list(new)
            if not current:
                break
        return found


def _importance(connection: ConnectedCardDTO) -> tuple[int, int, str]:
    if connection.is_change_of_start:
        rank = 0
    elif connection.kind in CHANGES:
        rank = 1
    else:
        rank = 3 if connection.kind in ("mentions", "same_subject") else 2
    return connection.step, rank, connection.card.title
