"""Thin runner around the existing chat_tools.py handlers.

The handlers themselves are reused verbatim — we don't re-wrap them as
LangChain `@tool` functions because (a) they need per-request context
(DB session, project_id, citation registry) that doesn't fit a
stateless `@tool` signature, and (b) our specialists each call a fixed
small set of tools, so we don't need the model-driven tool-loop that
`@tool + bind_tools + ToolNode` would buy us.

Instead, every tool invocation goes through `run_tool`, which:
  1. Writes a `tool_call` payload to LangGraph's `StreamWriter` so
     the runner's `stream(stream_mode="custom")` loop can map it to
     an SSE `tool_call` event for the frontend.
  2. Writes a `tool_result` event with a one-line synopsis after the
     handler returns.
  3. For `search` calls specifically, also writes a `citations` event
     with the cumulative CitationDTO snapshot, so the UI can promote
     `[N]` markers to clickable badges as the synthesizer streams its
     answer.
  4. Appends a ToolEventDTO to the passed-in `tool_events` list — the
     runner persists this on the assistant message so the tool-call
     strip survives a reload.

Each payload includes `"event": "<kind>"` so the runner can switch on
the event type when consuming the custom stream.

Returns the raw handler result dict so the caller (a specialist node)
can use it to construct Evidence.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from langgraph.types import StreamWriter
from sqlalchemy.orm import Session

from api.agents.chat_tools import TOOL_HANDLERS, ToolContext
from api.agents.graph.tool_results import build_tool_result, file_chunk_hits
from api.folder_paths import display_path_for_folder_id
from engine.providers.cancellation import check_cancelled
from engine.dto import CitationDTO, ToolEventDTO
from engine.repositories import FileRepository, FolderRepository, StoreRepository  # noqa: F401

log = logging.getLogger(__name__)


def make_context(
    *,
    project_id: UUID,
    session: Session,
    history_lines: list[str],
) -> ToolContext:
    """Build a fresh ToolContext for one turn. Citations accumulate on
    the context as `search` is called — the runner reads them at the end
    of the graph to assemble the final cumulative citation list."""
    return ToolContext(
        project_id=project_id,
        session=session,
        history_lines=history_lines,
    )


def run_tool(
    ctx: ToolContext,
    name: str,
    args: dict[str, Any],
    *,
    call_id: str,
    tool_events: list[ToolEventDTO],
    writer: StreamWriter | None = None,
) -> dict[str, Any]:
    """Run a tool and return the handler's raw output dict."""
    return run_tool_with_sources(
        ctx, name, args, call_id=call_id, tool_events=tool_events, writer=writer
    )[0]


def run_tool_with_sources(
    ctx: ToolContext,
    name: str,
    args: dict[str, Any],
    *,
    call_id: str,
    tool_events: list[ToolEventDTO],
    writer: StreamWriter | None = None,
    emit_citations: bool = True,
) -> tuple[dict[str, Any], list[CitationDTO]]:
    """Invoke one tool handler with full instrumentation: emit
    tool_call → run → emit tool_result (+ citations on search) → append
    a persisted ToolEventDTO. Returns the handler's raw output dict.

    `call_id` is the stable id the UI uses to match a tool_call event
    to its tool_result event. The caller (specialist node) generates it
    so multiple calls within one node get distinct ids.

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
    citation_start = len(ctx.citations)
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        result: dict[str, Any] = {"error": f"unknown tool: {name}"}
    else:
        try:
            result = handler(ctx, args)
        except Exception as e:  # noqa: BLE001 — surface as tool error, don't crash node
            log.exception("graph: tool %s failed", name)
            result = {"error": str(e)}

    check_cancelled()
    live = build_citations(ctx.session, ctx.citations) if name == "search" and ctx.citations else []
    sources = live[citation_start:]
    if name == "get_file_chunks" and "error" not in result:
        sources = build_citations(ctx.session, file_chunk_hits(result))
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

    # Live citations snapshot — only after a search call, only if it
    # produced hits. Mirrors the monolithic agent's behavior so the
    # frontend's [N] resolver works the same way. Callers that number
    # sources themselves publish their own snapshot instead.
    if emit_citations and writer is not None and name == "search" and ctx.citations:
        writer(
            {
                "event": "citations",
                "citations": [c.model_dump(mode="json") for c in live],
            }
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
        return f"{len(result.get('results', []))} results for {result.get('query', '')!r}"
    if name == "list_folders":
        n = len(result.get("folders", []))
        root = result.get("root_file_count", 0)
        return f"{n} folders, {root} root files"
    if name == "list_files":
        return f"{result.get('count', 0)} files"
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
