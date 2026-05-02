"""Search + LLM-summarize over a project's stores."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.repositories import StoreRepository
from api.vectors import Hit, get_vector_store
from engine.providers import get_embedding_provider, get_llm_provider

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


class StoreNotFoundError(LookupError):
    """Raised when a referenced store doesn't belong to the project."""


class DefaultStoreMissingError(RuntimeError):
    """Raised if a project has no default store."""


class SearchService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._stores = StoreRepository(session)
        self._embedding = get_embedding_provider()
        self._llm = get_llm_provider()
        self._vector_store = get_vector_store()

    def search(
        self,
        *,
        project_id: UUID,
        query: str,
        top_k: int = 5,
        score_threshold: float = 0.0,
        filter: dict[str, Any] | None = None,
        store_id: UUID | None = None,
    ) -> list[Hit]:
        target_store = self._resolve_store(project_id, store_id)
        [embedding] = self._embedding.embed([query])
        return self._vector_store.search(
            self._session,
            project_id=project_id,
            store_ids=[target_store],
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

    def _resolve_store(self, project_id: UUID, store_id: UUID | None) -> UUID:
        if store_id is not None:
            store = self._stores.find_by_project_and_id(project_id, store_id)
            if store is None:
                raise StoreNotFoundError(str(store_id))
            return store.id
        default = self._stores.get_default_for_project(project_id)
        if default is None:
            raise DefaultStoreMissingError(str(project_id))
        return default.id
