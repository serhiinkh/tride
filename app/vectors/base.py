from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.orm import Session


@dataclass
class Hit:
    chunk_id: UUID
    vector_store_file_id: UUID
    vector_store_id: UUID
    file_id: UUID
    content: str
    page_no: int | None
    score: float
    vector_rank: int | None
    lexical_rank: int | None


class VectorStore(Protocol):
    def search(
        self,
        session: Session,
        *,
        workspace_id: UUID,
        vector_store_ids: list[UUID],
        query_text: str,
        query_embedding: list[float],
        top_k: int = 5,
        score_threshold: float = 0.0,
        filter: dict[str, Any] | None = None,
        candidates_per_ranker: int = 50,
        rrf_k: int = 60,
    ) -> list[Hit]: ...
