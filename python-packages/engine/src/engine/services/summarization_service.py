"""Per-document summary + label generation.

Stage 3 of ingestion (after parse + embed). Produces a one-paragraph
summary and a short categorical label for each StoreFile, persisted on the
row itself. Idempotent — `summarize_store_file` is a no-op if `summary` is
already populated. Triggered by the worker (`summarize_job`) when the
final embed batch flips status to `completed`, and by the one-time
backfill CLI for files ingested before this feature shipped.

The summary + label feed the chat agent's `list_files` tool so it can pick
relevant documents without re-reading every chunk for an overview.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from engine.providers import get_llm_provider
from engine.providers.base import LLMProvider
from engine.repositories import (
    ChunkRepository,
    FileRepository,
    StoreFileRepository,
)

log = logging.getLogger(__name__)

# Maximum chunks fed into the prompt. Picks the first N (document is
# already chunked in reading order) — for almost every doc this captures
# the title, abstract, and intro, which is what the LLM needs for both
# the summary and the label.
SUMMARY_MAX_CHUNKS = 15

# Suggested taxonomy nudges the LLM toward stable categories so the
# Files tab can group by exact match. The LLM may still produce a label
# outside this list when nothing fits — that's intentional.
LABEL_TAXONOMY = [
    "Project Documentation",
    "System Architecture",
    "User Stories",
    "Meeting Notes",
    "Product Specs",
    "Design Specs",
    "API Reference",
    "Code Reference",
    "Research",
    "Data Reference",
    "Process / Runbook",
    "Marketing / Sales",
    "Legal / Compliance",
    "Other",
]

_SYSTEM_PROMPT = (
    "You are a librarian for an engineering team's knowledge base. For each "
    "document you receive, produce a JSON object with two fields:\n\n"
    "summary: 3-4 sentences extracting the key SUBJECT and concrete FACTS "
    "from the document — the system/topic it's about, who it's for, and "
    "3-5 specific things it says (named technologies, roles, processes, "
    "decisions, numbers). Write directly about the subject, NOT about the "
    "document. Avoid meta phrases like 'this document discusses', 'this "
    "doc covers', 'topics include'. A good summary reads like a Wikipedia "
    "lead paragraph, not a table of contents.\n\n"
    "label: one short categorical label (under 4 words) that groups this "
    "doc with siblings of the same KIND. Be discriminating — if you have "
    "ten architecture documents, splitting them into 'Architecture Spec', "
    "'Security Requirements', 'API Reference' is more useful than calling "
    "them all 'System Architecture'. Prefer reusing labels from the "
    "suggested taxonomy when a doc clearly fits one.\n\n"
    "Output strict JSON only."
)


class SummarizationService:
    """Owns the engine-side summary + label generation. Construct one per
    task with a fresh session; commits at completion."""

    def __init__(self, session: Session, llm: LLMProvider | None = None) -> None:
        self._session = session
        self._llm = llm or get_llm_provider()
        self._chunks = ChunkRepository(session)
        self._store_files = StoreFileRepository(session)
        self._files = FileRepository(session)

    def summarize_store_file(
        self, store_file_id: UUID, *, force: bool = False
    ) -> None:
        """Generate + persist summary + label for one StoreFile.

        Idempotent: if `summary` is already filled, returns immediately.
        Failures are logged but never raised — a missing summary degrades
        the chat agent's overview answer slightly but isn't worth retrying
        forever (the queue would loop). Backfill CLI can re-run.

        ``force=True`` regenerates even if a summary is already present.
        Used by the backfill CLI when the summary prompt changes and we
        want to refresh prior runs.
        """
        sf = self._store_files.lock_by_id(store_file_id)
        if sf is None:
            log.warning("summarize_job: store_file %s not found", store_file_id)
            return
        if sf.summary is not None and not force:
            log.info(
                "summarize_job: store_file %s already summarized (skip)",
                store_file_id,
            )
            return
        if sf.status != "completed":
            log.info(
                "summarize_job: store_file %s not completed yet (status=%s), skip",
                store_file_id,
                sf.status,
            )
            return

        file_row = self._files.get_by_id(sf.file_id)
        if file_row is None:
            log.warning(
                "summarize_job: file row missing for store_file %s", store_file_id
            )
            return

        chunks = self._chunks.list_by_store_file(store_file_id, limit=SUMMARY_MAX_CHUNKS)
        if not chunks:
            log.info(
                "summarize_job: store_file %s has no chunks, skipping",
                store_file_id,
            )
            return

        prompt = _build_prompt(
            filename=file_row.filename,
            folder_path=file_row.folder_path,
            chunks=[c.content for c in chunks],
        )

        try:
            raw = self._llm.generate(_SYSTEM_PROMPT, prompt)
            summary, label = _parse_response(raw)
        except Exception as e:  # noqa: BLE001
            log.exception(
                "summarize_job: LLM call failed for store_file %s", store_file_id
            )
            # Don't mark anything failed — the file is fine, just unsummarized.
            self._session.rollback()
            raise RuntimeError(f"summarization failed: {e}") from e

        self._store_files.set_summary_label(store_file_id, summary, label)
        self._session.commit()
        log.info(
            "summarize_job: store_file %s summarized (label=%r, %d chars)",
            store_file_id,
            label,
            len(summary),
        )


def _build_prompt(*, filename: str, folder_path: str, chunks: list[str]) -> str:
    body = "\n\n---\n\n".join(chunks)
    taxonomy = ", ".join(f'"{t}"' for t in LABEL_TAXONOMY)
    return (
        f"Filename: {filename}\n"
        f"Folder: {folder_path}\n\n"
        f"Suggested labels (reuse when the doc fits): {taxonomy}\n\n"
        f"Document content (first {len(chunks)} chunks):\n\n{body}\n\n"
        'Return JSON: {"summary": "...", "label": "..."}'
    )


def _parse_response(raw: str) -> tuple[str, str]:
    """Extract summary + label from the model's JSON response. Tolerates
    code-fence wrapping (```json ... ```) which some Gemini variants emit
    despite the system prompt telling them not to."""
    text = raw.strip()
    if text.startswith("```"):
        # Strip any opening fence ("```json" or "```") and the closing one.
        text = text.split("```")[1] if text.count("```") >= 2 else text
        if text.startswith("json"):
            text = text[4:]
        text = text.strip("` \n")
    data: dict[str, Any] = json.loads(text)
    summary = str(data["summary"]).strip()
    label = str(data["label"]).strip()[:64]  # column is VARCHAR(64)
    if not summary or not label:
        raise ValueError(f"empty summary or label: {data!r}")
    return summary, label
