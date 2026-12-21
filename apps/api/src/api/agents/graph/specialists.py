"""Specialist nodes — each owns ONE tool subset and ONE shape of work.

The decomposition is the whole point of the graph: instead of one
agent + one prompt that has to know how to handle every question type,
each specialist gets a focused job and a small tool surface. Adding a
new question shape adds a node here, not a paragraph to a giant prompt.

Specialists never decide intent — that's the planner's job. They read
`state.plan` to learn how aggressively to act (budget, target_label),
and emit Evidence the synthesizer composes into the final answer.

Session injection: specialists receive the per-request DB session via
LangGraph's `RunnableConfig.configurable["session"]`. The runner
populates this before invoking the graph; nodes access it via the
`config` argument LangGraph injects.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID, uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.types import StreamWriter

from api.agents.graph.state import AgentState, Evidence
from api.agents.graph.tools import build_citations, make_context, run_tool
from api.services.file_service import FileNotFoundError as TrideFileNotFoundError
from api.services.file_service import FileService
from api.vectors.base import Hit
from engine.dto import ToolEventDTO

log = logging.getLogger(__name__)


# How many top files the walker hands off to the deep_diver. Bounded so
# we don't blow the budget reading every file in a label set.
DEEP_DIVE_MAX_FILES = 5
# Corpus mapping and deep reads are single-turn evidence only, but they
# still need hard caps so one graph run cannot flood the synthesizer.
WALKER_FILE_LIST_LIMIT = 50
DEEP_DIVE_CHUNKS_PER_FILE = 30
# Search top_k for searcher node + deep_diver's "find by name" fallback.
SEARCHER_TOP_K = 8
DEEP_DIVE_LOOKUP_TOP_K = 5


# --- Searcher ---------------------------------------------------------


def searcher_node(
    state: AgentState, config: RunnableConfig, writer: StreamWriter
) -> dict[str, Any]:
    """Hybrid-search the corpus for the user's question. Used for
    `specific_fact` and `follow_up` intents.

    `SearchService.smart_search` (invoked through the `search` tool)
    already handles query rewriting + history-aware reformulation, so
    follow-ups don't need a separate rewrite step here."""
    session = config["configurable"]["session"]
    ctx = make_context(
        project_id=state.project_id,
        session=session,
        history_lines=state.history_lines,
    )
    tool_events: list[ToolEventDTO] = []

    result = run_tool(
        ctx,
        "search",
        {"query": state.user_message, "top_k": SEARCHER_TOP_K},
        call_id=f"searcher_{uuid4().hex[:8]}",
        tool_events=tool_events,
        writer=writer,
    )

    citations = build_citations(session, ctx.citations)
    raw = result.get("results", [])
    # Stash internal file_ids on raw_chunks so a downstream deep_diver
    # (in the deep_dive intent path) knows which files to drill into.
    # The model never sees raw_chunks — the synthesizer does, but it
    # only quotes content + cites by [N], so leaking file_id internally
    # is fine.
    for r, hit in zip(raw, ctx.citations, strict=False):
        r["_file_id"] = str(hit.file_id)

    summary = f"searched {state.user_message[:60]!r} → {len(raw)} hits"
    log.info("graph.searcher: %s", summary)

    ev = Evidence(
        source_node="searcher",
        summary=summary,
        citations=citations,
        raw_chunks=raw,
    )
    return {"evidence": [ev], "tool_events": tool_events}


# --- Walker -----------------------------------------------------------


def walker_node(state: AgentState, config: RunnableConfig, writer: StreamWriter) -> dict[str, Any]:
    """Map the corpus shape (folders + files) so the synthesizer
    understands what's available, and so the deep_diver knows which
    files to read in full. Used for `overview` and `comparison` (both
    surface the corpus first; comparison currently shares overview's
    walker pattern in v1)."""
    session = config["configurable"]["session"]
    ctx = make_context(
        project_id=state.project_id,
        session=session,
        history_lines=state.history_lines,
    )
    tool_events: list[ToolEventDTO] = []

    folders_result = run_tool(
        ctx,
        "list_folders",
        {},
        call_id=f"walker_{uuid4().hex[:8]}",
        tool_events=tool_events,
        writer=writer,
    )

    files_args: dict[str, Any] = {"limit": WALKER_FILE_LIST_LIMIT}
    label = state.plan.target_label if state.plan else None
    if label:
        files_args["label"] = label
    files_result = run_tool(
        ctx,
        "list_files",
        files_args,
        call_id=f"walker_{uuid4().hex[:8]}",
        tool_events=tool_events,
        writer=writer,
    )

    # Fallback: if a label filter returned nothing, repeat the call
    # without it so the synthesizer at least sees the full file list.
    # Better than telling the user "no files matched" when there ARE
    # files, just not under the planner's guessed label.
    if label and files_result.get("count", 0) == 0:
        log.info(
            "graph.walker: label=%r matched 0 files, falling back to unfiltered list",
            label,
        )
        files_result = run_tool(
            ctx,
            "list_files",
            {"limit": WALKER_FILE_LIST_LIMIT},
            call_id=f"walker_{uuid4().hex[:8]}",
            tool_events=tool_events,
            writer=writer,
        )

    summary = (
        f"mapped {len(folders_result.get('folders', []))} folders, "
        f"{files_result.get('count', 0)} files" + (f" (label={label!r})" if label else "")
    )
    log.info("graph.walker: %s", summary)

    ev = Evidence(
        source_node="walker",
        summary=summary,
        citations=[],
        raw_chunks=[{"folders": folders_result, "files": files_result}],
    )
    return {"evidence": [ev], "tool_events": tool_events}


# --- DeepDiver --------------------------------------------------------


def deep_diver_node(
    state: AgentState, config: RunnableConfig, writer: StreamWriter
) -> dict[str, Any]:
    """Read selected files in full. Two arrival paths:

    1. After walker + searcher (overview/comparison intent) — pick the
       top N files from walker's list AND/OR the dominant file from the
       searcher's hits and `get_file_chunks` on each.
    2. After searcher alone (direct deep_dive intent) — drill into the
       file the searcher found most evidence in.

    No-op (returns no evidence) if neither path produces a file id —
    synthesizer falls back to whatever evidence the prior nodes left."""
    session = config["configurable"]["session"]
    ctx = make_context(
        project_id=state.project_id,
        session=session,
        history_lines=state.history_lines,
    )
    tool_events: list[ToolEventDTO] = []

    candidate_file_ids = _file_ids_from_walker(state)
    if not candidate_file_ids:
        # No walker pass — try to pull dominant file_ids from prior
        # searcher evidence (deep_dive intent path).
        candidate_file_ids = _file_ids_from_searcher(state, limit=DEEP_DIVE_MAX_FILES)

    if not candidate_file_ids:
        log.info("graph.deep_diver: no file ids to read, no-op")
        return {"evidence": [], "tool_events": tool_events}

    file_ids = _ready_file_ids(
        session=session,
        project_id=state.project_id,
        file_ids=candidate_file_ids,
        limit=DEEP_DIVE_MAX_FILES,
    )
    if not file_ids:
        log.info("graph.deep_diver: no completed files with indexed chunks to read, no-op")
        return {"evidence": [], "tool_events": tool_events}

    chunks_per_file: list[dict[str, Any]] = []
    hits: list[Hit] = []
    for fid in file_ids:
        result = run_tool(
            ctx,
            "get_file_chunks",
            {"file_id": fid, "limit": DEEP_DIVE_CHUNKS_PER_FILE},
            call_id=f"deepdiver_{uuid4().hex[:8]}",
            tool_events=tool_events,
            writer=writer,
        )
        chunks_per_file.append({"file_id": fid, "result": result})

        for chunk in result.get("chunks", []):
            hits.append(
                Hit(
                    chunk_id=UUID(chunk["chunk_id"]),
                    store_file_id=UUID(chunk["store_file_id"]),
                    store_id=UUID(chunk["store_id"]),
                    file_id=UUID(fid),
                    content=chunk["content"],
                    page_no=chunk["page_no"],
                    score=0.0,  # Direct reading has no retrieval rank.
                    vector_rank=None,
                    lexical_rank=None,
                )
            )
    summary = f"read {len(chunks_per_file)} files in full"
    log.info("graph.deep_diver: %s", summary)

    ev = Evidence(
        source_node="deep_diver",
        summary=summary,
        citations=build_citations(session, hits),
        raw_chunks=chunks_per_file,
    )
    return {"evidence": [ev], "tool_events": tool_events}


# --- helpers ----------------------------------------------------------


def _file_ids_from_walker(state: AgentState) -> list[str]:
    """Pull file ids out of any walker Evidence the state already
    contains. Walker stores its result as one raw_chunks entry shaped
    `{"folders": ..., "files": {"count": N, "files": [...]}}`."""
    out: list[str] = []
    for ev in state.evidence:
        if ev.source_node != "walker":
            continue
        for payload in ev.raw_chunks:
            files_block = payload.get("files", {}) if isinstance(payload, dict) else {}
            for f in files_block.get("files", []):
                fid = f.get("id")
                if fid:
                    out.append(fid)
    return out


def _file_ids_from_searcher(state: AgentState, *, limit: int) -> list[str]:
    """Rank file_ids from prior searcher Evidence by how many hits each
    file accounts for, return the top N. The searcher node stashes
    `_file_id` on each raw_chunks entry for exactly this lookup."""
    by_file: dict[str, int] = {}
    for ev in state.evidence:
        if ev.source_node != "searcher":
            continue
        for chunk in ev.raw_chunks:
            fid = chunk.get("_file_id") if isinstance(chunk, dict) else None
            if fid:
                by_file[fid] = by_file.get(fid, 0) + 1
    ranked = sorted(by_file.items(), key=lambda kv: kv[1], reverse=True)
    return [fid for fid, _ in ranked[:limit]]


def _ready_file_ids(
    *,
    session: Any,
    project_id: UUID,
    file_ids: list[str],
    limit: int,
) -> list[str]:
    """Return candidate files that are safe for a deep read.

    `get_file_chunks` is a visible tool call. Calling it for files that
    are still ingesting, failed, unsupported, or have no indexed chunks
    creates noisy `0 chunks` entries in the UI. Keep the readiness check
    internal so the tool strip only shows useful deep reads.
    """
    files = FileService(session)
    out: list[str] = []
    seen: set[str] = set()
    for file_id in file_ids:
        if file_id in seen:
            continue
        seen.add(file_id)
        parsed = _safe_uuid(file_id)
        if parsed is None:
            log.info("graph.deep_diver: skipping invalid file id %r", file_id)
            continue
        try:
            file_dto = files.get(project_id, parsed)
        except TrideFileNotFoundError:
            log.info("graph.deep_diver: skipping missing file %s", file_id)
            continue
        if not any(attachment.status == "completed" for attachment in file_dto.attachments):
            log.info(
                "graph.deep_diver: skipping file %s because ingestion is not completed",
                file_id,
            )
            continue
        if not files.list_chunks(
            project_id=project_id,
            file_id=parsed,
            limit=1,
            active_only=True,
        ):
            log.info("graph.deep_diver: skipping file %s because it has no indexed chunks", file_id)
            continue
        out.append(file_id)
        if len(out) >= limit:
            break
    return out


def _safe_uuid(value: str) -> UUID | None:
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None
