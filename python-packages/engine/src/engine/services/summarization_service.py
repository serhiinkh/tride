"""Per-document summary + label generation.

Stage 3 of ingestion (after parse + embed). Produces a short
Markdown summary and a short categorical label for each StoreFile, persisted on the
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
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.document_dates import DatePrecision, format_date, parse_date
from engine.document_kinds import DOCUMENT_KINDS, KIND_GUIDE, UNKNOWN_KIND, normalize_kind
from engine.document_text import DOCUMENT_RULE, document_block, new_block_id
from engine.document_tags import normalize_tags

from engine.providers import get_llm_provider
from engine.providers.usage_context import usage_context
from engine.providers.base import LLMProvider
from engine.models import DocumentMetadata
from engine.queues import get_queue
from engine.repositories import (
    ChunkRepository,
    ConnectedSourceItemRepository,
    DocumentMetadataRepository,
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
    "document you receive, produce a JSON object with generic document metadata.\n\n"
    "summary: Markdown that a person can scan. Start with one or two sentences on "
    "the key SUBJECT and who it is for. Then leave an empty line and give 2-5 bullet "
    "points with concrete FACTS (named technologies, roles, processes, decisions, "
    "numbers). Each point is one short sentence that starts with a bold name of one "
    "to three words, like '- **Notice period:** 30 days for both sides.' When the "
    "document has little content, write only the sentences. No headings, tables, "
    "links or images. Write directly about the subject, NOT about the document. "
    "Avoid meta phrases like 'this document discusses', 'this doc covers', "
    "'topics include'.\n\n"
    "label: one short categorical label (under 4 words) that groups this "
    "doc with siblings of the same KIND. Be discriminating — if you have "
    "ten architecture documents, splitting them into 'Architecture Spec', "
    "'Security Requirements', 'API Reference' is more useful than calling "
    "them all 'System Architecture'. Prefer reusing labels from the "
    "suggested taxonomy when a doc clearly fits one.\n\n"
    f"document_kind: exactly one of these kinds, or {UNKNOWN_KIND} when none fits. "
    f"{KIND_GUIDE}\n\n"
    "artifact_role: the document's role, such as decision_record, plan, "
    "requirements, implementation_note, review, transcript, reference, or "
    "unknown.\n\n"
    "event_at: when the event the document describes happened, or null when "
    "unknown. effective_at: when the document became valid or relevant, or null. "
    "Write both dates only as exactly as the document or its filename gives them: "
    "2026, 2026-03 or 2026-03-15, with a time only if one is given. Never invent "
    "a month or a day. "
    "When the document has entries for several dates, such as a log, event_at is the "
    "month of the latest entry, like 2026-06. Dates it only mentions, such as "
    "deadlines, are not entries.\n\n"
    "entities: array of important people, organizations, products, systems, "
    "vendors, or teams. topics: 2-5 concise, relevant topic tags, with fewer "
    "when there is little content. Prefer existing project tag names when "
    "they accurately describe the topic. Avoid synonymous or overly broad "
    "tags, name one topic per tag, and do not invent facts to fill the list. Write labels and topics "
    "in sentence case, preserving acronyms such as API and SQL. status_signals: "
    "array of status words present in the document, such as blocked, active, "
    "completed, proposed, deprecated, approved.\n\n"
    "confidence: number from 0 to 1 for metadata confidence.\n\n"
    f"Output strict JSON only.\n\n{DOCUMENT_RULE}"
)


@dataclass(frozen=True)
class SummaryResult:
    summary: str
    label: str
    document_kind: str | None
    artifact_role: str | None
    event_at: datetime | None
    effective_at: datetime | None
    entities: list[str]
    topics: list[str]
    status_signals: list[str]
    confidence: float | None
    event_precision: DatePrecision | None = None
    effective_precision: DatePrecision | None = None


class SummarizationService:
    """Owns the engine-side summary + label generation. Construct one per
    task with a fresh session; commits at completion."""

    def __init__(self, session: Session, llm: LLMProvider | None = None) -> None:
        self._session = session
        self._llm = llm or get_llm_provider()
        self._chunks = ChunkRepository(session)
        self._connected_items = ConnectedSourceItemRepository(session)
        self._document_metadata = DocumentMetadataRepository(session)
        self._store_files = StoreFileRepository(session)
        self._files = FileRepository(session)

    def summarize_store_file(self, store_file_id: UUID, *, force: bool = False) -> None:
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
        if (
            sf.summary is not None
            and self._document_metadata.exists_for_file(sf.file_id)
            and not force
        ):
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
            log.warning("summarize_job: file row missing for store_file %s", store_file_id)
            return

        chunks = self._chunks.list_by_store_file(store_file_id, limit=SUMMARY_MAX_CHUNKS)
        if not chunks:
            log.info(
                "summarize_job: store_file %s has no chunks, skipping",
                store_file_id,
            )
            return

        existing_tags = normalize_tags(self._document_metadata.tag_vocabulary(file_row.project_id))
        prompt = _build_prompt(
            filename=file_row.filename,
            folder_path=file_row.folder_path,
            chunks=[c.content for c in chunks],
            existing_tags=existing_tags,
        )

        try:
            with usage_context(file_row.project_id, "document.summarize"):
                raw = self._llm.generate(_SYSTEM_PROMPT, prompt)
            result = _parse_response(raw, existing_tags=existing_tags)
        except Exception as e:  # noqa: BLE001
            # Summary is "nice to have" — a missing one only degrades
            # the chat agent's overview answers. The file is fully
            # ingested + searchable. Log a clean warning, persist the
            # error reason in `summary_error` so operators can query
            # which files need retry, and exit normally — never surface
            # as a failed task.
            error_msg = f"{type(e).__name__}: {e}"
            log.warning(
                "summarize_job: store_file %s — model output didn't "
                "parse, leaving without summary: %s",
                store_file_id,
                error_msg,
            )
            self._session.rollback()
            # Open a fresh transaction to record the error row-locally.
            self._store_files.set_summary_error(store_file_id, error_msg)
            self._session.commit()
            return

        self._store_files.set_summary_label(store_file_id, result.summary, result.label)
        source_item = self._connected_items.get_by_file_id(file_row.id)
        deterministic_event_at = _infer_datetime_from_text(
            f"{file_row.filename} {file_row.folder_path}"
        )
        self._document_metadata.upsert(
            DocumentMetadata(
                file_id=file_row.id,
                project_id=file_row.project_id,
                document_kind=result.document_kind,
                artifact_role=result.artifact_role,
                event_at=result.event_at or deterministic_event_at,
                effective_at=result.effective_at,
                # A date from the filename is always a full day.
                event_precision=result.event_precision
                or ("day" if deterministic_event_at else None),
                effective_precision=result.effective_precision,
                source_created_at=file_row.created_at,
                source_modified_at=source_item.external_modified_at if source_item else None,
                entities=result.entities,
                topics=result.topics,
                status_signals=result.status_signals,
                metadata_text=_metadata_text(
                    filename=file_row.filename,
                    folder_path=file_row.folder_path,
                    summary=result.summary,
                    label=result.label,
                    result=result,
                ),
                confidence=result.confidence,
            )
        )
        if get_settings().document_connections:
            get_queue().enqueue_with(
                self._session, "connect_document_job", {"file_id": str(file_row.id)}
            )
        self._session.commit()
        log.info(
            "summarize_job: store_file %s summarized (label=%r, %d chars)",
            store_file_id,
            result.label,
            len(result.summary),
        )


def _build_prompt(
    *, filename: str, folder_path: str, chunks: list[str], existing_tags: list[str] | None = None
) -> str:
    """Build the user prompt for one document.

    Schema-enforcement strategy: put strong, explicit instructions AFTER
    the document content so the schema is the freshest thing in the
    model's attention. Smaller OSS models otherwise drift toward
    "JSON-ifying the input" when the input itself is structured data
    (CSVs of transactions, JSON exports, etc.) — they mirror the input
    shape rather than producing the requested envelope. Naming that
    failure mode explicitly in the prompt + giving a concrete example
    closes most of the gap without needing strict JSON-schema mode at
    the inference layer.
    """
    block_id = new_block_id()
    body = document_block("\n\n---\n\n".join(chunks), block_id)
    source = document_block(f"Filename: {filename}\nFolder: {folder_path}", block_id)
    taxonomy = ", ".join(f'"{t}"' for t in LABEL_TAXONOMY)
    return (
        f"{source}\n\n"
        f"Suggested labels (reuse when the doc fits): {taxonomy}\n\n"
        f"Existing project tags (reuse exact names when relevant): {json.dumps(existing_tags or [])}\n\n"
        f"Document content (first {len(chunks)} chunks):\n\n{body}\n\n"
        "---\n\n"
        "Now produce a JSON object describing the document above. The "
        "object MUST have EXACTLY these keys (no others):\n"
        '  - "summary": a Markdown string with one or two sentences about the '
        "subject, then 2-5 bullet points with its key facts.\n"
        '  - "label": a short categorical label (under 4 words), in sentence case.\n'
        f'  - "document_kind": one of {", ".join(DOCUMENT_KINDS)}, {UNKNOWN_KIND}.\n'
        '  - "artifact_role": a generic role string.\n'
        '  - "event_at": date string such as 2026, 2026-03 or 2026-03-15, or null.\n'
        '  - "effective_at": date string in the same form, or null.\n'
        '  - "entities": array of strings.\n'
        '  - "topics": 2-5 relevant, short topic tags. Reuse existing project names when they fit.\n'
        "    Use sentence case for tags and preserve acronyms such as API and SQL.\n"
        '  - "status_signals": array of strings.\n'
        '  - "confidence": number from 0 to 1.\n\n'
        "IMPORTANT: even if the document above contains structured data "
        "(transactions, records, tables, CSV rows, JSON arrays), do NOT "
        "mirror that structure in your output. The output is ALWAYS the "
        "same envelope describing the document.\n\n"
        "Example of a valid response (note the only keys are "
        "the requested metadata keys):\n"
        '{"summary": "Q3 budget review of the spend in engineering, sales and '
        "marketing.\\n\\n- **Overspent:** Cloud infrastructure is $120K over budget.\\n"
        "- **Underspent:** Marketing campaigns cost less than planned.\\n"
        '- **Q4 plan:** A reallocation between departments is proposed.", '
        '"label": "Budget report", '
        '"document_kind": "report", '
        '"artifact_role": "review", '
        '"event_at": null, '
        '"effective_at": "2026-10", '
        '"entities": ["engineering", "sales", "marketing"], '
        '"topics": ["Budget", "Cloud infrastructure"], '
        '"status_signals": ["proposed"], '
        '"confidence": 0.82}\n\n'
        "Output ONLY the JSON object now. No preamble, no commentary, "
        "no code fences."
    )


def _parse_response(raw: str, *, existing_tags: list[str] | None = None) -> SummaryResult:
    """Extract summary + label from the model's JSON response.

    Tolerant of:
    - Empty/whitespace-only output (raises a clear ValueError instead of
      a confusing JSONDecodeError).
    - Code-fence wrapping (```json ... ``` or just ``` ... ```), which
      both Gemini and Qwen-class models emit despite system prompt.
    - Prose preamble/epilogue around the JSON ("Sure, here's the JSON:
      {...}"); the regex finds the first balanced-looking object.
    """
    if not raw or not raw.strip():
        raise ValueError("model returned empty response")

    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```")[1] if text.count("```") >= 2 else text
        if text.startswith("json"):
            text = text[4:]
        text = text.strip("` \n")

    # Pull out the first balanced-looking {...} block. Greedy DOTALL
    # spans from the first `{` to the last `}` — handles both prose
    # before AND after the JSON, which smaller models love to add
    # ("Sure, here you go: {...}\nLet me know if that helps!").
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match is None:
        raise ValueError(f"no JSON object found in model output: {text[:120]!r}")
    text = match.group(0)

    # A summary has several lines, and models sometimes write the line breaks as they are.
    data: dict[str, Any] = json.loads(text, strict=False)
    summary = str(data.get("summary", "")).strip()
    label = str(data.get("label", "")).strip()[:64]  # column is VARCHAR(64)
    if not summary or not label:
        raise ValueError(f"empty summary or label: {data!r}")
    event_at, event_precision = parse_date(data.get("event_at"))
    effective_at, effective_precision = parse_date(data.get("effective_at"))
    return SummaryResult(
        summary=summary,
        label=label,
        document_kind=normalize_kind(data.get("document_kind")),
        artifact_role=_optional_string(data.get("artifact_role")),
        event_at=event_at,
        effective_at=effective_at,
        entities=_string_list(data.get("entities")),
        topics=normalize_tags(_string_list(data.get("topics")), vocabulary=existing_tags or []),
        status_signals=_string_list(data.get("status_signals")),
        confidence=_parse_confidence(data.get("confidence")),
        event_precision=event_precision,
        effective_precision=effective_precision,
    )


def _optional_string(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower().replace(" ", "_")[:128]
    return text or None


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item).strip()
        key = text.casefold()
        if not text or key in seen:
            continue
        seen.add(key)
        out.append(text[:128])
    return out[:30]


def _parse_confidence(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(1.0, parsed))


def _infer_datetime_from_text(text: str) -> datetime | None:
    match = re.search(
        r"(?P<year>20\d{2})[-_](?P<month>\d{2})[-_](?P<day>\d{2})"
        r"(?:\s+(?P<hour>\d{1,2})[:_](?P<minute>\d{2})"
        r"(?:\s+GMT(?P<offset_sign>[+-])(?P<offset_hour>\d{2}):(?P<offset_minute>\d{2}))?)?",
        text,
    )
    if match is None:
        return None
    parts = match.groupdict()
    hour = int(parts["hour"] or 0)
    minute = int(parts["minute"] or 0)
    tz = timezone.utc
    if parts["offset_sign"] and parts["offset_hour"] and parts["offset_minute"]:
        offset_minutes = int(parts["offset_hour"]) * 60 + int(parts["offset_minute"])
        if parts["offset_sign"] == "-":
            offset_minutes = -offset_minutes
        tz = timezone(timedelta(minutes=offset_minutes))
    parsed = datetime(
        int(parts["year"]),
        int(parts["month"]),
        int(parts["day"]),
        hour,
        minute,
        tzinfo=tz,
    )
    return parsed


def _metadata_text(
    *,
    filename: str,
    folder_path: str,
    summary: str,
    label: str,
    result: SummaryResult,
) -> str:
    pieces = [
        filename,
        folder_path,
        label,
        result.document_kind or "",
        result.artifact_role or "",
        summary,
        " ".join(result.entities),
        " ".join(result.topics),
        " ".join(result.status_signals),
    ]
    if event_date := format_date(result.event_at, result.event_precision):
        pieces.append(event_date)
    if effective_date := format_date(result.effective_at, result.effective_precision):
        pieces.append(effective_date)
    return " ".join(piece for piece in pieces if piece).strip()
