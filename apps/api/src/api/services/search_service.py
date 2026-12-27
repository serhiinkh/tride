"""Search + LLM-summarize over a project's stores."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.vectors import Hit, get_vector_store
from engine.document_dates import DATE_RULE
from engine.document_text import DOCUMENT_RULE, document_block, new_block_id
from engine.file_notes import ordered_chunk_texts
from engine.providers import get_embedding_provider, get_llm_provider
from engine.providers.usage_context import usage_context
from engine.repositories import ChunkRepository, StoreRepository

log = logging.getLogger(__name__)

# Rewriter caps. Two pulls a balance between recall (more variants reach
# more relevant chunks) and cost/latency (each variant is one extra
# hybrid-search round-trip). Three including the original is the cap.
_REWRITE_VARIANT_LIMIT = 3
_SMALL_CORPUS_CHUNK_LIMIT = 200
_MIN_CANDIDATES_PER_RANKER = 50
_MAX_CANDIDATES_PER_RANKER = 500
_CANDIDATES_PER_RESULT = 40
_DEFAULT_MAX_RESULTS_PER_FILE = 2
# Newest first. The file's page and `read_file` show all of them.
_MAX_ATTACHED_NOTES_PER_FILE = 5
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
    "say so plainly. " + DATE_RULE + " " + DOCUMENT_RULE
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


def _adaptive_candidates_per_ranker(eligible_chunk_count: int, top_k: int) -> int:
    if eligible_chunk_count <= 0 or top_k <= 0:
        return 0
    if eligible_chunk_count <= _SMALL_CORPUS_CHUNK_LIMIT:
        return eligible_chunk_count
    scaled = min(_MAX_CANDIDATES_PER_RANKER, top_k * _CANDIDATES_PER_RESULT)
    return min(eligible_chunk_count, max(_MIN_CANDIDATES_PER_RANKER, scaled))


def _select_diverse_hits(
    hits: list[Hit],
    *,
    top_k: int,
    max_results_per_file: int | None = _DEFAULT_MAX_RESULTS_PER_FILE,
) -> list[Hit]:
    if top_k <= 0:
        return []
    if max_results_per_file is None or max_results_per_file <= 0:
        return hits[:top_k]

    selected: list[Hit] = []
    selected_chunk_ids: set[Any] = set()
    per_file_counts: dict[Any, int] = {}

    for hit in hits:
        count = per_file_counts.get(hit.file_id, 0)
        if count >= max_results_per_file:
            continue
        selected.append(hit)
        selected_chunk_ids.add(hit.chunk_id)
        per_file_counts[hit.file_id] = count + 1
        if len(selected) >= top_k:
            return sorted(selected, key=lambda h: h.score, reverse=True)

    if len(selected) < top_k:
        for hit in hits:
            if hit.chunk_id in selected_chunk_ids:
                continue
            selected.append(hit)
            selected_chunk_ids.add(hit.chunk_id)
            if len(selected) >= top_k:
                break

    return sorted(selected, key=lambda h: h.score, reverse=True)


class SearchService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._stores = StoreRepository(session)
        self._chunks = ChunkRepository(session)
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
        max_results_per_file: int | None = _DEFAULT_MAX_RESULTS_PER_FILE,
        file_ids: list[UUID] | None = None,
    ) -> list[Hit]:
        target_store = self._resolve_store(project_id, store_id)
        hits = self._search_pool(
            project_id=project_id,
            store_id=target_store,
            query=query,
            top_k=top_k,
            score_threshold=score_threshold,
            filter=filter,
            file_ids=file_ids,
        )
        return self._with_notes(
            _select_diverse_hits(hits, top_k=top_k, max_results_per_file=max_results_per_file)
        )

    def _with_notes(self, hits: list[Hit]) -> list[Hit]:
        """Put the notes of a file right after its first passage, also when the search did
        not find them. Otherwise a reader could take corrected text for current."""
        found = {hit.chunk_id for hit in hits}
        notes: dict[UUID, list[Hit]] = {}
        saved = self._chunks.list_notes([hit.store_file_id for hit in hits]) if hits else []
        texts = ordered_chunk_texts(saved)
        hits = [
            replace(hit, content=texts[hit.chunk_id]) if hit.chunk_id in texts else hit
            for hit in hits
        ]
        for chunk in reversed(saved):
            if chunk.id in found:
                continue
            first = next(hit for hit in hits if hit.store_file_id == chunk.store_file_id)
            attached = notes.setdefault(first.chunk_id, [])
            if len(attached) >= _MAX_ATTACHED_NOTES_PER_FILE:
                continue
            attached.append(
                Hit(
                    chunk_id=chunk.id,
                    store_file_id=first.store_file_id,
                    store_id=first.store_id,
                    file_id=first.file_id,
                    content=texts[chunk.id],
                    page_no=None,
                    score=first.score,
                    vector_rank=None,
                    lexical_rank=None,
                )
            )
        return [found_hit for hit in hits for found_hit in (hit, *notes.get(hit.chunk_id, []))]

    def _search_pool(
        self,
        *,
        project_id: UUID,
        store_id: UUID,
        query: str,
        top_k: int,
        score_threshold: float,
        filter: dict[str, Any] | None,
        file_ids: list[UUID] | None = None,
    ) -> list[Hit]:
        eligible_count = self._vector_store.count_eligible_chunks(
            self._session,
            project_id=project_id,
            store_ids=[store_id],
            filter=filter,
            file_ids=file_ids,
        )
        candidates_per_ranker = _adaptive_candidates_per_ranker(eligible_count, top_k)
        if candidates_per_ranker == 0:
            return []

        with usage_context(project_id, "search.embed"):
            [embedding] = self._embedding.embed([query])
        hits = self._vector_store.search(
            self._session,
            project_id=project_id,
            store_ids=[store_id],
            query_text=query,
            query_embedding=embedding,
            top_k=candidates_per_ranker,
            score_threshold=score_threshold,
            filter=filter,
            file_ids=file_ids,
            candidates_per_ranker=candidates_per_ranker,
        )
        return hits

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
        max_results_per_file: int | None = _DEFAULT_MAX_RESULTS_PER_FILE,
        file_ids: list[UUID] | None = None,
        rewrite: bool = True,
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

        `rewrite=False` searches the query as given, for callers whose model
        already writes and refines its own search phrases.
        """
        if rewrite:
            with usage_context(project_id, "search.rewrite"):
                variants = self._rewrite_queries(user_query, history_lines or [])
        else:
            variants = [user_query]
        log.info("smart_search: %d variants for %r", len(variants), user_query)
        target_store = self._resolve_store(project_id, store_id)

        # Map chunk_id → (best score, hit) so we can dedupe with max-score.
        merged: dict[Any, tuple[float, Hit]] = {}
        for q in variants:
            try:
                hits = self._search_pool(
                    project_id=project_id,
                    store_id=target_store,
                    query=q,
                    top_k=top_k,
                    score_threshold=score_threshold,
                    filter=filter,
                    file_ids=file_ids,
                )
            except Exception:  # noqa: BLE001
                log.exception("smart_search: variant %r failed, skipping", q)
                continue
            for h in hits:
                prev = merged.get(h.chunk_id)
                if prev is None or h.score > prev[0]:
                    merged[h.chunk_id] = (h.score, h)
        ordered = sorted(merged.values(), key=lambda t: t[0], reverse=True)
        return self._with_notes(
            _select_diverse_hits(
                [h for _, h in ordered],
                top_k=top_k,
                max_results_per_file=max_results_per_file,
            )
        )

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
        project_id: UUID | None = None,
    ) -> SummaryDTO:
        if not contents:
            return SummaryDTO(answer="The provided context does not contain an answer.")

        block_id = new_block_id()
        blocks = "\n\n".join(
            f"[{i}] {document_block(c, block_id)}" for i, c in enumerate(contents, start=1)
        )
        today = f"{datetime.now(timezone.utc):%Y-%m-%d}"
        user_prompt = f"Context:\n{blocks}\n\nToday: {today}\nQuestion: {query}"
        with usage_context(project_id, "search.answer"):
            text = self._llm.generate(_SYSTEM_PROMPT, user_prompt)
        prompt = PromptDebugDTO(system=_SYSTEM_PROMPT, user=user_prompt) if include_prompt else None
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
