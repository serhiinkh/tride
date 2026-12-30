"""Follows the graph for one person.

The graph knows what is connected, not who may see it. So every step reads the cards it found
again in PostgreSQL, where the rule of `engine/readers.py` hides the others, and the next step
starts only from cards that are left.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto.card import CardDTO, ConnectedCardDTO
from engine.graph import get_graph
from engine.repositories import CardRepository


class CardNotFoundError(Exception):
    """Also for a card that this person may not see."""


@dataclass(frozen=True)
class CardGraphService:
    session: Session

    def connected(
        self, project_id: UUID, card_id: UUID, *, steps: int = 1
    ) -> list[ConnectedCardDTO]:
        """Cards within one or two connections. The closest come first."""
        cards = CardRepository(self.session)
        if cards.get(project_id, card_id) is None:
            raise CardNotFoundError(str(card_id))
        graph = get_graph()
        if graph is None:
            return []
        found: list[ConnectedCardDTO] = []
        seen, start = {card_id}, [card_id]
        for step in range(1, min(steps, 2) + 1):
            links = graph.links(project_id, start)
            visible = {
                card.id: card
                for card in cards.list_by_ids(project_id, (link.other_id for link in links))
            }
            new = [li for li in links if li.other_id in visible and li.other_id not in seen]
            found += [
                ConnectedCardDTO(
                    card=CardDTO.model_validate(visible[link.other_id]),
                    kind=link.kind,
                    found_by=link.found_by,
                    outgoing=link.outgoing,
                    from_card_id=link.card_id,
                    step=step,
                )
                for link in new
            ]
            start = list(dict.fromkeys(link.other_id for link in new))
            seen.update(start)
            if not start:
                break
        return found

    def related(self, project_id: UUID, card_id: UUID, *, limit: int = 10) -> list[CardDTO]:
        """Cards about the same topics or by the same people."""
        cards = CardRepository(self.session)
        if cards.get(project_id, card_id) is None:
            raise CardNotFoundError(str(card_id))
        graph = get_graph()
        if graph is None:
            return []
        ids = graph.sharing(project_id, card_id)
        visible = {card.id: card for card in cards.list_by_ids(project_id, ids)}
        return [CardDTO.model_validate(visible[i]) for i in ids if i in visible][:limit]
