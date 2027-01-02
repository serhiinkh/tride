from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from engine.vectors import VectorSet


@dataclass
class Hit:
    chunk_id: UUID
    store_file_id: UUID
    store_id: UUID
    file_id: UUID
    content: str
    page_no: int | None
    score: float
    vector_rank: int | None
    lexical_rank: int | None


@dataclass
class TicketHit:
    """The part of one ticket that fits best. `card_id` opens the ticket."""

    card_id: UUID
    title: str
    status: str | None
    facts: str
    url: str | None
    date: str | None
    content: str


class VectorStore(Protocol):
    def count_eligible_chunks(
        self,
        session: Session,
        *,
        project_id: UUID,
        store_ids: list[UUID],
        vectors: VectorSet,
        filter: dict[str, Any] | None = None,
        file_ids: list[UUID] | None = None,
    ) -> int: ...

    def search(
        self,
        session: Session,
        *,
        project_id: UUID,
        store_ids: list[UUID],
        query_text: str,
        query_embedding: list[float],
        vectors: VectorSet,
        top_k: int = 5,
        score_threshold: float = 0.0,
        filter: dict[str, Any] | None = None,
        file_ids: list[UUID] | None = None,
        candidates_per_ranker: int = 50,
        rrf_k: int = 60,
    ) -> list[Hit]: ...
