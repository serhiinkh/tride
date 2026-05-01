from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.providers import get_embedding_provider, get_llm_provider
from app.vectors import Hit, get_vector_store

_SYSTEM_PROMPT = (
    "You answer questions strictly from the provided context. "
    "Cite sources inline using bracketed numbers like [1], [2] that match "
    "the numbered context blocks. If the context does not contain the answer, "
    "say so plainly."
)


@dataclass
class PromptDebug:
    system: str
    user: str


@dataclass
class Answer:
    answer: str
    prompt: PromptDebug | None = None


def search(
    session: Session,
    *,
    workspace_id: UUID,
    vector_store_ids: list[UUID],
    query: str,
    top_k: int = 5,
    score_threshold: float = 0.0,
    filter: dict[str, Any] | None = None,
) -> list[Hit]:
    [embedding] = get_embedding_provider().embed([query])
    return get_vector_store().search(
        session,
        workspace_id=workspace_id,
        vector_store_ids=vector_store_ids,
        query_text=query,
        query_embedding=embedding,
        top_k=top_k,
        score_threshold=score_threshold,
        filter=filter,
    )


def summarize(
    *,
    query: str,
    contents: list[str],
    include_prompt: bool = False,
) -> Answer:
    if not contents:
        return Answer(answer="The provided context does not contain an answer.")

    blocks = "\n\n".join(f"[{i + 1}] {c}" for i, c in enumerate(contents))
    user_prompt = f"Context:\n{blocks}\n\nQuestion: {query}"
    text = get_llm_provider().generate(_SYSTEM_PROMPT, user_prompt)
    prompt = PromptDebug(system=_SYSTEM_PROMPT, user=user_prompt) if include_prompt else None
    return Answer(answer=text, prompt=prompt)
