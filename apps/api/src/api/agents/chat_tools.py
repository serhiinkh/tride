"""Tools the chat agent can invoke. Each tool wraps an existing service
call and returns JSON-serializable output sized for an LLM context.

Tools are registered in `TOOL_SPECS` (the schemas the model sees) and
`TOOL_HANDLERS` (callable implementations). The handler signature is
`(ctx: ToolContext, args: dict) -> dict` — the agent looks up by name.

All tools here are read-only and project-scoped (`edit_tools.py` has the ones
that prepare a file edit). Membership is enforced
upstream by the chat router's dep, so we don't re-check here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

# Import services from their modules directly (not the package init) to
# avoid a circular import: api.services.__init__ → chat_service →
# agents.graph.runner → graph.orchestrator → chat_tools → api.services.
from api.agents.ticket_tools import TICKET_TOOL_HANDLERS, TICKETS_IN_SEARCH, add_tickets
from api.services.file_service import FileService
from api.services.folder_service import FolderService
from api.services.search_service import SearchService
from api.vectors import Hit
from engine.document_kinds import DOCUMENT_KINDS, normalize_kind
from engine.dto import CitationDTO
from engine.providers.base import ToolSpec
from engine.repositories import DocumentCandidate, DocumentMetadataRepository

log = logging.getLogger(__name__)


# Hard caps so a tool result can't blow the context window. Tuned for
# Gemini 2.5 Flash's ~1M-token context but conservative — we want lots
# of headroom for the conversation + final answer.
MAX_FILES_PER_LIST = 50
MAX_CHUNKS_PER_FILE = 30
SEARCH_DEFAULT_TOP_K = 5
# How many documents `latest` keeps.
LATEST_DOCUMENTS = 5


@dataclass
class ToolContext:
    """Per-message agent context. Holds the DB session + scoping ids and
    the citation registry that's appended to as `search` is called."""

    project_id: UUID
    session: Session
    history_lines: list[str]
    # Citation registry: every Hit returned from `search` gets pushed
    # here so we can build CitationDTOs at the end of the turn. Index +
    # 1 is the citation number the model sees as `id` in tool results.
    citations: list[Hit] = field(default_factory=list)
    # Parts of tickets that the tools of this turn found.
    ticket_sources: list[CitationDTO] = field(default_factory=list)
    has_tickets: bool = False
    # False when the caller's model writes its own search phrases (the loop
    # engine), so search skips the extra rewrite request.
    rewrite_queries: bool = True
    # The person asking. None switches off the tools that prepare edits.
    user_id: UUID | None = None
    # Files with a change already prepared in this answer.
    proposed_file_ids: set[UUID] = field(default_factory=set)
    # New files prepared in this answer, as folder and lowercase name.
    drafted_files: set[tuple[UUID | None, str]] = field(default_factory=set)


# --- Tool specs (sent to the model) ---

TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="search",
        description=(
            "Hybrid (semantic + lexical) search over the project's documents. "
            "Use for specific factual questions. Returns numbered chunks; cite "
            "them in your answer as [id]."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Short search phrase (a few words).",
                },
                "top_k": {
                    "type": "integer",
                    "description": (f"How many results to return (1-{SEARCH_DEFAULT_TOP_K * 2})."),
                },
                "document_kinds": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(DOCUMENT_KINDS)},
                    "description": (
                        "Search only documents of these kinds. Decisions are often in "
                        "meeting_notes too."
                    ),
                },
                "date_from": {
                    "type": "string",
                    "description": "Only documents dated on or after this day (YYYY-MM-DD).",
                },
                "date_to": {
                    "type": "string",
                    "description": "Only documents dated on or before this day (YYYY-MM-DD).",
                },
                "latest": {
                    "type": "boolean",
                    "description": (
                        f"Search only the {LATEST_DOCUMENTS} newest documents that match the "
                        "other filters. Needs document_kinds or a date."
                    ),
                },
            },
            "required": ["query"],
        },
    ),
    ToolSpec(
        name="list_folders",
        description=(
            "Returns the project's folder tree as a flat list with file counts. "
            "Use FIRST for overview questions like 'what is this project about'."
        ),
        parameters_schema={"type": "object", "properties": {}},
    ),
    ToolSpec(
        name="list_files",
        description=(
            "List files with their auto-generated summaries + categorical labels. "
            "Use for overview questions or to discover what's in a folder. "
            "Optionally filter by folder_id (UUID) or label (e.g. "
            "'System Architecture')."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "folder_id": {
                    "type": "string",
                    "description": "Restrict to one folder (UUID). Omit for all files.",
                },
                "label": {
                    "type": "string",
                    "description": (
                        "Restrict to files with this categorical label "
                        "(exact match, case-insensitive)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": f"Max files to return (1-{MAX_FILES_PER_LIST}).",
                },
            },
        },
    ),
    ToolSpec(
        name="get_file_chunks",
        description=(
            "Return up to N chunks of one file in reading order. Use for a "
            "deep-dive into a specific document after `list_files` or `search` "
            "surfaced its file_id."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "file_id": {"type": "string", "description": "File UUID."},
                "limit": {
                    "type": "integer",
                    "description": f"Max chunks (1-{MAX_CHUNKS_PER_FILE}).",
                },
            },
            "required": ["file_id"],
        },
    ),
]


# --- Tool handlers ---


def _document_filter(args: dict[str, Any]) -> dict[str, Any] | None:
    """The filters for `find_candidates`, or None when the model set none."""
    raw_kinds = args.get("document_kinds") or []
    if isinstance(raw_kinds, str):
        raw_kinds = [raw_kinds]
    kinds = [kind for raw in raw_kinds if (kind := normalize_kind(raw)) in DOCUMENT_KINDS]
    start = _parse_day(args.get("date_from"), "date_from")
    end = _parse_day(args.get("date_to"), "date_to")
    if not kinds and start is None and end is None:
        return None
    return {
        "document_kinds": kinds or None,
        "event_at_start": start,
        "event_at_end": end + timedelta(days=1) if end else None,
        "limit": LATEST_DOCUMENTS if args.get("latest") is True else None,
    }


def _parse_day(raw: Any, name: str) -> datetime | None:
    if raw in (None, ""):
        return None
    try:
        return datetime.strptime(str(raw)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as e:
        raise ValueError(f"{name} must be a date such as 2026-03-01") from e


def _matching_documents(ctx: ToolContext, filters: dict[str, Any]) -> list[DocumentCandidate]:
    return DocumentMetadataRepository(ctx.session).find_candidates(
        project_id=ctx.project_id, query_terms=[], order_latest=True, **filters
    )


def tool_search(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query", "")).strip()
    if not query:
        return {"error": "query is required"}
    top_k = int(args.get("top_k", SEARCH_DEFAULT_TOP_K))
    top_k = max(1, min(top_k, SEARCH_DEFAULT_TOP_K * 2))

    try:
        document_filter = _document_filter(args)
    except ValueError as e:
        return {"error": str(e)}
    matching = _matching_documents(ctx, document_filter) if document_filter else []

    service = SearchService(ctx.session)

    def run(file_ids: list[UUID] | None) -> list[Hit]:
        return service.smart_search(
            project_id=ctx.project_id,
            user_query=query,
            history_lines=ctx.history_lines,
            top_k=top_k,
            file_ids=file_ids,
            rewrite=ctx.rewrite_queries,
        )

    hits = run([d.file_id for d in matching]) if matching else []
    filtered = bool(hits)
    if not filtered:
        # Kinds and dates are assigned by a model and can be missing or wrong.
        hits = run(None)

    files = _files_by_id(ctx.session, ctx.project_id, [h.file_id for h in hits])
    results: list[dict[str, Any]] = []
    for h in hits:
        ctx.citations.append(h)
        f = files.get(h.file_id)
        results.append(
            {
                # Stable 1-based id the model uses for [N] citations. Cumulative
                # across all `search` calls in this turn.
                "id": len(ctx.citations),
                "filename": f.filename if f else "",
                "folder_path": f.folder_display_path if f else "/",
                "label": _attachment_label(f),
                "page_no": h.page_no,
                "score": round(h.score, 4),
                "content": h.content,
            }
        )
    out: dict[str, Any] = {"query": query, "results": results}
    # Tickets have none of the kinds and dates that a filter asks for.
    if ctx.has_tickets and document_filter is None:
        out["tickets"] = add_tickets(ctx, service, query, min(top_k, TICKETS_IN_SEARCH))
    if document_filter and not filtered:
        out["note"] = "Nothing matched the filters, so all documents were searched."
    elif filtered:
        out["note"] = (
            f"Only the {len(matching)} documents matching the filters were searched. Their "
            "kinds and dates can be wrong, so search without filters if the answer is missing."
        )
        found = {h.file_id for h in hits}
        out["filtered_files"] = [
            {
                "filename": d.filename,
                "document_kind": d.document_kind,
                "date": d.date,
            }
            for d in matching
            if d.file_id in found
        ]
    return out


def tool_list_folders(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    folders = FolderService(ctx.session).list(project_id=ctx.project_id, active_only=True)
    files = FileService(ctx.session).list(ctx.project_id, active_only=True)
    counts: dict[UUID, int] = {}
    for f in files:
        if f.folder_id is not None:
            counts[f.folder_id] = counts.get(f.folder_id, 0) + 1
    root_count = sum(1 for f in files if f.folder_id is None)
    return {
        "root_file_count": root_count,
        "folders": [
            {
                "id": str(fld.id),
                "path": fld.display_path,
                "name": fld.name,
                "file_count": counts.get(fld.id, 0),
            }
            for fld in sorted(folders, key=lambda x: x.display_path)
        ],
    }


def tool_list_files(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    folder_id_raw = args.get("folder_id")
    label_filter = args.get("label")
    limit = int(args.get("limit", MAX_FILES_PER_LIST))
    limit = max(1, min(limit, MAX_FILES_PER_LIST))

    files_svc = FileService(ctx.session)
    folder_id = _safe_uuid(folder_id_raw) if folder_id_raw else None
    files = files_svc.list(ctx.project_id, folder_id=folder_id, active_only=True)

    out: list[dict[str, Any]] = []
    for f in files:
        att = f.attachments[0] if f.attachments else None
        if label_filter:
            if not att or not att.label:
                continue
            if att.label.casefold() != str(label_filter).casefold():
                continue
        out.append(
            {
                "id": str(f.id),
                "filename": f.filename,
                "folder_path": f.folder_display_path,
                "label": att.label if att else None,
                "summary": att.summary if att else None,
                "status": att.status if att else "unknown",
            }
        )
        if len(out) >= limit:
            break
    return {"count": len(out), "files": out}


def tool_get_file_chunks(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    file_id = _safe_uuid(args.get("file_id"))
    if file_id is None:
        return {"error": "file_id is required and must be a UUID"}
    limit = int(args.get("limit", MAX_CHUNKS_PER_FILE))
    limit = max(1, min(limit, MAX_CHUNKS_PER_FILE))

    files_svc = FileService(ctx.session)
    try:
        chunks = files_svc.list_chunks(
            project_id=ctx.project_id,
            file_id=file_id,
            limit=limit,
            active_only=True,
        )
    except Exception as e:  # noqa: BLE001
        return {"error": f"could not load chunks: {e}"}
    return {
        "file_id": str(file_id),
        "chunks": [
            {
                "chunk_id": str(c.id),
                "store_file_id": str(c.store_file_id),
                "store_id": str(c.store_id),
                "ordinal": c.ordinal,
                "page_no": c.page_no,
                "content": c.content,
            }
            for c in chunks
        ],
    }


TOOL_HANDLERS = {
    "search": tool_search,
    "list_folders": tool_list_folders,
    "list_files": tool_list_files,
    "get_file_chunks": tool_get_file_chunks,
    **TICKET_TOOL_HANDLERS,
}


# --- internal helpers ---


def _safe_uuid(raw: Any) -> UUID | None:
    if raw is None:
        return None
    try:
        return UUID(str(raw))
    except (ValueError, TypeError):
        return None


def _files_by_id(session: Session, project_id: UUID, file_ids: list[UUID]) -> dict[UUID, Any]:
    """Batch-fetch files by id, returns {id: FileDTO}. Used to enrich
    search results with filename/folder_path/label without N+1 queries."""
    if not file_ids:
        return {}
    # Reuse FileService.list to keep DTO shape consistent (label lives on
    # the attachment). Filtering in Python is fine — projects have ~hundreds
    # of files at most.
    all_files = FileService(session).list(project_id, active_only=True)
    wanted = set(file_ids)
    return {f.id: f for f in all_files if f.id in wanted}


def _attachment_label(file_dto) -> str | None:
    if not file_dto or not file_dto.attachments:
        return None
    return file_dto.attachments[0].label
