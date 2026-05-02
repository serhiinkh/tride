"""Search + summarize. Absorbs the former `rag/query.py` module."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.services.vector_store_service import VectorStoreNotFoundError
from api.vectors import Hit, get_vector_store
from engine.providers import get_embedding_provider, get_llm_provider
from engine.repositories import VectorStoreRepository

_SYSTEM_PROMPT = (
    "You answer questions strictly from the provided context. "
    "Cite sources inline using bracketed numbers like [1], [2] that match "
    "the numbered context blocks. If the context does not contain the answer, "
    "say so plainly."
)


@dataclass
class PromptDebugDTO:
    system: str
    user: str


@dataclass
class SummaryDTO:
    answer: str
    prompt: PromptDebugDTO | None = None


class EmptyVectorStoreIdsError(ValueError):
    """Raised when search is called with no vector_store_ids."""


class SearchService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._stores = VectorStoreRepository(session)
        self._embedding = get_embedding_provider()
        self._llm = get_llm_provider()
        self._vector_store = get_vector_store()

    def search(
        self,
        *,
        workspace_id: UUID,
        vector_store_ids: list[UUID],
        query: str,
        top_k: int = 5,
        score_threshold: float = 0.0,
        filter: dict[str, Any] | None = None,
    ) -> list[Hit]:
        self._require_stores(workspace_id, vector_store_ids)
        [embedding] = self._embedding.embed([query])
        return self._vector_store.search(
            self._session,
            workspace_id=workspace_id,
            vector_store_ids=vector_store_ids,
            query_text=query,
            query_embedding=embedding,
            top_k=top_k,
            score_threshold=score_threshold,
            filter=filter,
        )

    def summarize(
        self,
        *,
        query: str,
        contents: list[str],
        include_prompt: bool = False,
    ) -> SummaryDTO:
        if not contents:
            return SummaryDTO(answer="The provided context does not contain an answer.")

        blocks = "\n\n".join(f"[{i + 1}] {c}" for i, c in enumerate(contents))
        user_prompt = f"Context:\n{blocks}\n\nQuestion: {query}"
        text = self._llm.generate(_SYSTEM_PROMPT, user_prompt)
        prompt = (
            PromptDebugDTO(system=_SYSTEM_PROMPT, user=user_prompt) if include_prompt else None
        )
        return SummaryDTO(answer=text, prompt=prompt)

    def _require_stores(self, workspace_id: UUID, ids: list[UUID]) -> None:
        if not ids:
            raise EmptyVectorStoreIdsError("vector_store_ids must not be empty")
        found = self._stores.find_existing_ids(workspace_id, ids)
        missing = set(ids) - found
        if missing:
            raise VectorStoreNotFoundError(
                f"vector stores not found: {sorted(str(m) for m in missing)}"
            )
