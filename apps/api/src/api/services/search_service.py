"""Search + LLM-summarize over a project's stores."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.repositories import StoreRepository
from api.vectors import Hit, get_vector_store
from engine.providers import get_embedding_provider, get_llm_provider

log = logging.getLogger(__name__)

# Rewriter caps. Two pulls a balance between recall (more variants reach
# more relevant chunks) and cost/latency (each variant is one extra
# hybrid-search round-trip). Three including the original is the cap.
_REWRITE_VARIANT_LIMIT = 3
_REWRITE_SYSTEM = (
    "You help a knowledge-base search engine. Given the recent "
    "conversation and the user's latest message, produce 2-3 SHORT search "
    "queries (a few words each, no question marks) that together capture "
    "what to look for. If the message is a follow-up like 'tell me more', "
    "use the prior turn to anchor your queries on the actual topic. "
    'Output strict JSON: {"queries": ["...", "..."]}'
)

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


def _parse_query_list(raw: str) -> list[str]:
    """Pull `queries: [...]` out of the rewriter's response. Tolerates
    code-fence wrapping (` ```json ... ``` `) and silently drops
    non-string entries."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```")[1] if text.count("```") >= 2 else text
        if text.startswith("json"):
            text = text[4:]
        text = text.strip("` \n")
    data: dict[str, Any] = json.loads(text)
    items = data.get("queries", [])
    if not isinstance(items, list):
        return []
    return [str(q) for q in items if isinstance(q, str) and q.strip()]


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

    def smart_search(
        self,
        *,
        project_id: UUID,
        user_query: str,
        history_lines: list[str] | None = None,
        top_k: int = 5,
        score_threshold: float = 0.0,
        filter: dict[str, Any] | None = None,
        store_id: UUID | None = None,
    ) -> list[Hit]:
        """Conversation-aware retrieval with query rewriting.

        Asks the LLM to expand the user's message (in context of the last
        few turns) into 2-3 short search variants, runs each through the
        hybrid retriever, then unions + dedupes by chunk_id keeping the
        max RRF score. The original `user_query` is always included as a
        variant — insurance against the rewriter dropping the actual
        intent. Falls back to single-shot `search()` if the rewriter call
        fails.

        `history_lines` is a list of pre-formatted lines like
        `"User: …"`, `"Assistant: …"` (oldest first). Caller decides how
        much history to include — typically the last 2-4 turns.
        """
        variants = self._rewrite_queries(user_query, history_lines or [])
        log.info("smart_search: %d variants for %r", len(variants), user_query)

        # Map chunk_id → (best score, hit) so we can dedupe with max-score.
        merged: dict[Any, tuple[float, Hit]] = {}
        for q in variants:
            try:
                hits = self.search(
                    project_id=project_id,
                    query=q,
                    top_k=top_k,
                    score_threshold=score_threshold,
                    filter=filter,
                    store_id=store_id,
                )
            except Exception:  # noqa: BLE001
                log.exception("smart_search: variant %r failed, skipping", q)
                continue
            for h in hits:
                prev = merged.get(h.chunk_id)
                if prev is None or h.score > prev[0]:
                    merged[h.chunk_id] = (h.score, h)
        ordered = sorted(merged.values(), key=lambda t: t[0], reverse=True)
        return [h for _, h in ordered[:top_k]]

    def _rewrite_queries(self, user_query: str, history_lines: list[str]) -> list[str]:
        """Returns the deduped variant list including the original. On
        any rewriter failure (network, parse, empty list), returns just
        the original — search degrades to single-shot."""
        history_block = "\n".join(history_lines).strip() or "(no prior turns)"
        prompt = (
            f"Recent conversation:\n{history_block}\n\n"
            f"User's latest message: {user_query}\n\n"
            "Output the JSON object now."
        )
        try:
            raw = self._llm.generate(_REWRITE_SYSTEM, prompt)
        except Exception:  # noqa: BLE001
            log.exception("smart_search: rewriter LLM call failed, using original only")
            return [user_query]

        try:
            extracted = _parse_query_list(raw)
        except Exception:  # noqa: BLE001
            log.warning("smart_search: failed to parse rewriter output: %r", raw)
            return [user_query]

        # Always include the original first — protects against the
        # rewriter losing intent. Dedupe case-insensitively, preserve
        # order, cap at the variant limit.
        out: list[str] = []
        seen: set[str] = set()
        for q in [user_query, *extracted]:
            key = q.strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(q.strip())
            if len(out) >= _REWRITE_VARIANT_LIMIT:
                break
        return out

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
