"""Thin runner around the existing chat_tools.py handlers.

The handlers themselves are reused verbatim — we don't re-wrap them as
LangChain `@tool` functions because (a) they need per-request context
(DB session, project_id, citation registry) that doesn't fit a
stateless `@tool` signature, and (b) the orchestrator runs its own
provider-level tool loop with code-owned limits, so it doesn't need
`@tool + bind_tools + ToolNode`.

Instead, every tool invocation goes through `run_tool_with_sources`, which:
  1. Writes a `tool_call` payload to LangGraph's `StreamWriter` so
     the runner's `stream(stream_mode="custom")` loop can map it to
     an SSE `tool_call` event for the frontend.
  2. Writes a `tool_result` event with a one-line synopsis after the
     handler returns.
  3. Appends a ToolEventDTO to the passed-in `tool_events` list — the
     runner persists this on the assistant message so the tool-call
     strip survives a reload.

Each payload includes `"event": "<kind>"` so the runner can switch on
the event type when consuming the custom stream.

Returns the raw handler result and the call's citable passages. The
orchestrator numbers them in its source registry and publishes the
`citations` snapshot itself.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from langgraph.types import StreamWriter
from sqlalchemy.orm import Session

from api.agents.chat_tools import TOOL_HANDLERS, ToolContext
from api.agents.edit_tools import (
    EDIT_TOOL_HANDLERS,
    LIST_SUGGESTIONS_TOOL,
    PROPOSE_EDIT_TOOL,
    PROPOSE_FILE_TOOL,
    READ_FILE_TOOL,
)
from api.agents.graph.tool_results import build_tool_result, file_chunk_hits
from api.agents.ticket_tools import READ_TICKET_TOOL, SEARCH_TICKETS_TOOL, has_tickets
from api.folder_paths import display_path_for_folder_id
from api.services.file_service import FileService
from engine.providers.cancellation import check_cancelled
from engine.dto import CitationDTO, ToolEventDTO
from engine.repositories import FileRepository, FolderRepository, StoreRepository  # noqa: F401

log = logging.getLogger(__name__)


def make_context(
    *,
    project_id: UUID,
    session: Session,
    history_lines: list[str],
    user_id: UUID | None = None,
) -> ToolContext:
    """Build a fresh ToolContext for one turn. Citations accumulate on
    the context as `search` is called — the runner reads them at the end
    of the graph to assemble the final cumulative citation list."""
    return ToolContext(
        project_id=project_id,
        session=session,
        history_lines=history_lines,
        user_id=user_id,
        has_tickets=has_tickets(session, project_id, user_id),
    )


def run_tool_with_sources(
    ctx: ToolContext,
    name: str,
    args: dict[str, Any],
    *,
    call_id: str,
    tool_events: list[ToolEventDTO],
    writer: StreamWriter | None = None,
) -> tuple[dict[str, Any], list[CitationDTO]]:
    """Invoke one tool handler with full instrumentation: emit
    tool_call → run → emit tool_result → append a persisted ToolEventDTO.
    Returns the handler's raw output and the call's citable passages.

    `call_id` is the stable id the UI uses to match a tool_call event
    to its tool_result event. The caller generates it so multiple calls
    within one node get distinct ids.

    `writer` is LangGraph's `StreamWriter` (injected into the calling
    node via the `writer` parameter); when present, custom events flow
    through it to `stream_mode='custom'`. Tests / direct callers can
    pass `None` to skip event emission.
    """
    if writer is not None:
        writer(
            {
                "event": "tool_call",
                "id": call_id,
                "name": name,
                "arguments": args,
            }
        )

    check_cancelled()
    citation_start, ticket_start = len(ctx.citations), len(ctx.ticket_sources)
    handler = TOOL_HANDLERS.get(name) or EDIT_TOOL_HANDLERS.get(name)
    if handler is None:
        result: dict[str, Any] = {"error": f"unknown tool: {name}"}
    else:
        try:
            result = handler(ctx, args)
        except Exception as e:  # noqa: BLE001 — surface as tool error, don't crash node
            log.exception("graph: tool %s failed", name)
            result = {"error": str(e)}

    # A prepared edit is already stored. Report it before stopping, or the stopped
    # answer would save a suggestion it never shows.
    if name != PROPOSE_EDIT_TOOL:
        check_cancelled()
    live = build_citations(ctx.session, ctx.citations) if name == "search" and ctx.citations else []
    sources = live[citation_start:]
    if name == "get_file_chunks" and "error" not in result:
        sources = build_citations(ctx.session, file_chunk_hits(result))
    sources = sources + ctx.ticket_sources[ticket_start:]
    snapshot = build_tool_result(name, result, sources)
    summary = _summarize(name, result)
    if writer is not None:
        writer(
            {
                "event": "tool_result",
                "id": call_id,
                "name": name,
                "summary": summary,
                "result": snapshot.model_dump(mode="json") if snapshot is not None else None,
            }
        )
    tool_events.append(
        ToolEventDTO(
            id=call_id,
            name=name,
            arguments=args,
            summary=summary,
            result=snapshot,
        )
    )

    return result, sources


def build_citations(session: Session, hits: list) -> list[CitationDTO]:
    """Turn the running list of search Hits into CitationDTOs. Position
    N in the output is the value the agent's search tool exposed as
    `id: N+1` to the model — same indexing as the monolithic agent's
    `_build_citations` (which this replaces)."""
    if not hits:
        return []
    file_ids = list({h.file_id for h in hits})
    file_rows = FileRepository(session).find_many_by_ids(file_ids)
    files = {f.id: f for f in file_rows}
    folder_display_paths: dict[UUID, str] = {}
    if file_rows:
        folders = FolderRepository(session).list_by_project(file_rows[0].project_id)
        by_folder_id = {folder.id: folder for folder in folders}
        folder_display_paths = {
            folder.id: display_path_for_folder_id(folder.id, by_folder_id) for folder in folders
        }
    dates = (
        FileService(session).list_file_dates(file_rows[0].project_id, file_ids) if file_rows else {}
    )
    out: list[CitationDTO] = []
    for h in hits:
        f = files.get(h.file_id)
        out.append(
            CitationDTO(
                chunk_id=h.chunk_id,
                file_id=h.file_id,
                store_file_id=h.store_file_id,
                filename=f.filename if f else "",
                folder_path=_file_display_path(f, folder_display_paths),
                page_no=h.page_no,
                dates=dates.get(h.file_id),
                content=h.content,
                score=h.score,
            )
        )
    return out


def _summarize(name: str, result: dict[str, Any]) -> str:
    """One-line human-readable synopsis of a tool result (for the UI
    strip + tool_events persistence). Don't dump the full body."""
    if "error" in result:
        return f"error: {result['error']}"
    if name == "search":
        count = len(result.get("results", [])) + result.get("tickets", 0)
        return f"{count} results for {result.get('query', '')!r}"
    if name == SEARCH_TICKETS_TOOL:
        return f"{result['count']} tickets for {result['query']!r}"
    if name == READ_TICKET_TOOL:
        return f"read {result['title']}"
    if name == "list_folders":
        n = len(result.get("folders", []))
        root = result.get("root_file_count", 0)
        return f"{n} folders, {root} root files"
    if name == "list_files":
        return f"{result.get('count', 0)} files"
    if name == READ_FILE_TOOL:
        return f"read {result['filename']}"
    if name == PROPOSE_EDIT_TOOL:
        return f"prepared a change to {result['filename']}"
    if name == PROPOSE_FILE_TOOL:
        return f"prepared a new file {result['filename']}"
    if name == LIST_SUGGESTIONS_TOOL:
        return f"{result['total']} suggested updates"
    if name == "get_file_chunks":
        return f"{len(result.get('chunks', []))} chunks"
    return "ok"


def _file_display_path(f: Any, folder_display_paths: dict[UUID, str]) -> str:
    if f is None:
        return "/"
    if f.folder_id is not None:
        return folder_display_paths.get(f.folder_id, "/")
    if getattr(f, "source_type", "direct_upload") != "direct_upload":
        return f.folder_path or "/"
    return "/"
