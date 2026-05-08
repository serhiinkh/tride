"""ChatAgent — tool-using loop that drives a single user message to a
final answer. Yields events as it goes so the streaming endpoint can
forward them as SSE.

Termination: the model returns text (no `tool_calls`), or we hit
`MAX_ITERATIONS`. Tool errors are surfaced back to the model as a tool
result with an `error` key so it can recover (re-query / give up
gracefully) rather than crashing the loop.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.agents.chat_tools import (
    TOOL_HANDLERS,
    TOOL_SPECS,
    ToolContext,
)
from api.repositories import StoreRepository
from engine.dto import CitationDTO
from engine.providers import get_llm_provider
from engine.providers.base import (
    LLMProvider,
    LlmMessage,
    ToolCall,
    TurnTextChunk,
    TurnThought,
    TurnToolCall,
)
from engine.repositories import FileRepository

log = logging.getLogger(__name__)

MAX_ITERATIONS = 5
# Hard cap per planning round to prevent a single tool result from
# eating the whole context (e.g. a misbehaving `get_file_chunks` call).
MAX_TOOL_RESULT_CHARS = 30_000

_SYSTEM_PROMPT = (
    "You are a knowledge-base assistant. Use the provided tools to answer "
    "the user's question about their project's documents.\n\n"
    "Tool guidance:\n"
    "- For SPECIFIC factual questions (a name, a number, how something works), "
    "use `search` directly with focused queries.\n"
    "- For OVERVIEW questions ('what is this project about', 'summarize what "
    "we have on X', 'compare X and Y'), follow this pattern:\n"
    "    1. Call `list_folders` to see the project's structure.\n"
    "    2. Call `list_files` (optionally filtered by label or folder) to "
    "       see what each document is about.\n"
    "    3. Call `search` AT LEAST TWICE with broad complementary queries "
    "       like 'purpose goals objectives', 'users roles stakeholders', "
    "       'how the system works', 'key technologies and integrations', "
    "       'security and compliance requirements'. The list_files "
    "       summaries alone are NOT enough — they describe the docs, not "
    "       the subject. You must pull actual content with `search` to give "
    "       a concrete, well-sourced answer.\n"
    "- For DEEP-DIVES into one document, use `get_file_chunks` once you "
    "  have its id from list_files or search.\n"
    "- You may call multiple tools across iterations; refine queries when "
    "  the first attempt returns weak results.\n\n"
    "Citation rule (MANDATORY):\n"
    "- You MUST call `search` AT LEAST ONCE before producing any final "
    "  answer. Even for overview questions, list_folders/list_files alone "
    "  are not enough — they describe the corpus, but only `search` returns "
    "  citable chunks. An answer without `search` results CANNOT be cited "
    "  and will appear broken to the user.\n"
    "- Every `search` result has an integer `id`. Cite sources inline as "
    "  [N] where N matches that id. Do NOT cite list_folders / list_files / "
    "  get_file_chunks results — they are scaffolding, not evidence.\n"
    "- Do NOT invent citation numbers. If you have not called `search`, do "
    "  not write any [N] markers.\n\n"
    "Answer style:\n"
    "- Match length to question complexity. Specific factual questions "
    "  stay concise (2-4 sentences).\n"
    "- Overview / summary / comparison questions deserve a structured "
    "  answer: a one-sentence lead, then 3-6 short bulleted sections with "
    "  bold sub-headings (e.g. **Core functionality:**, **Security:**) "
    "  covering the concrete facts you found. NO meta-commentary like "
    "  'this project includes documents about X' — write directly about "
    "  the subject.\n"
    "- Be specific: name actual systems, tools, numbers, roles, "
    "  technologies surfaced by `search`. Generic answers are a failure.\n"
    "- If the corpus does not contain the answer, say so plainly."
)


@dataclass
class AgentEvent:
    """Discriminated event the agent emits. The streaming endpoint maps
    these to SSE events. Variants:

    - kind="tool_call":   {id, name, arguments}
    - kind="tool_result": {id, name, summary}  (one-line synopsis, not full body)
    - kind="citations":   {citations}        (cumulative list, fired
                                              after every `search` call
                                              so the UI can render [N]
                                              badges live as the answer
                                              streams; final list ships
                                              again on `done` for safety)
    - kind="thought":     {id, text}         (streamed reasoning chunks
                                              when thinking mode is on;
                                              accumulated client-side
                                              by `id` and shown in the
                                              tool strip as a brain pill)
    - kind="text_chunk":  {text}              (final-answer streaming)
    - kind="done":        {citations, full_text, tool_events}
    - kind="error":       {message}
    """

    kind: str
    data: dict[str, Any]


class ChatAgent:
    def __init__(
        self,
        *,
        project_id: UUID,
        session: Session,
        history_lines: list[str],
        thinking: bool = False,
        llm: LLMProvider | None = None,
    ) -> None:
        self._project_id = project_id
        self._session = session
        self._history_lines = history_lines
        self._thinking = thinking
        self._llm = llm or get_llm_provider()

    def run(
        self,
        prior_messages: list[LlmMessage],
        user_message: str,
    ) -> Iterator[AgentEvent]:
        """Drive one user message to completion. `prior_messages` is the
        conversation history (already mapped to LlmMessage); `user_message`
        is the new user turn."""
        ctx = ToolContext(
            project_id=self._project_id,
            session=self._session,
            history_lines=self._history_lines,
        )
        # Conversation buffer that grows as we loop. Starts with prior
        # turns + the new user message.
        conv: list[LlmMessage] = [
            *prior_messages,
            LlmMessage(role="user", content=user_message),
        ]
        # Persisted record of every tool call + result this turn — gets
        # written to chat_messages.tool_events so the UI can replay it.
        tool_events: list[dict[str, Any]] = []
        search_calls = 0
        # If we already coached the model once for skipping search, don't
        # do it again — bounce out to a real answer instead of looping.
        coached_for_search = False

        # `committed_text` accumulates ONLY text from rounds we keep
        # (i.e. not discarded coaching attempts). The "done" event ships
        # this as full_text and the DB persists it.
        committed_text_parts: list[str] = []

        for iteration in range(MAX_ITERATIONS):
            # Live-stream text only once we know the round is committable.
            # Pre-search rounds risk being coached away (and would
            # otherwise show-then-hide), so we buffer them instead.
            can_stream_live = search_calls > 0 or coached_for_search

            round_text_parts: list[str] = []
            round_tool_calls: list[ToolCall] = []
            # Per-round thought accumulator. One thought event spans a
            # planning round; the agent forwards each chunk live (so the
            # UI sees the brain pill update progressively) and persists
            # the joined text to tool_events for replay.
            thought_id = f"thought_{iteration}"
            thought_parts: list[str] = []
            try:
                for evt in self._llm.generate_with_tools_stream(
                    _SYSTEM_PROMPT, conv, TOOL_SPECS, thinking=self._thinking
                ):
                    if isinstance(evt, TurnTextChunk):
                        round_text_parts.append(evt.text)
                        if can_stream_live:
                            yield AgentEvent("text_chunk", {"text": evt.text})
                    elif isinstance(evt, TurnToolCall):
                        round_tool_calls.append(evt.call)
                    elif isinstance(evt, TurnThought):
                        thought_parts.append(evt.text)
                        yield AgentEvent(
                            "thought",
                            {"id": thought_id, "text": evt.text},
                        )
            except Exception as e:  # noqa: BLE001
                log.exception(
                    "chat agent: LLM stream failed at iteration %d", iteration
                )
                yield AgentEvent("error", {"message": str(e)})
                return

            round_text = "".join(round_text_parts)
            round_thought = "".join(thought_parts)
            if round_thought:
                # Persist as a single tool_events entry so reload shows
                # the same brain pill that streamed live.
                tool_events.append(
                    {
                        "id": thought_id,
                        "name": "thought",
                        "arguments": {},
                        "summary": round_thought,
                    }
                )

            if round_tool_calls:
                # Mixed turn: text (a "thought" preface) + tool calls. If
                # we live-streamed it, great. If we buffered it, flush now
                # in one go before the tool calls execute — the user sees
                # the thought right before the matching pill.
                if round_text and not can_stream_live:
                    yield AgentEvent("text_chunk", {"text": round_text})
                if round_text:
                    committed_text_parts.append(round_text)
                conv.append(
                    LlmMessage(
                        role="assistant",
                        content=round_text,
                        tool_calls=round_tool_calls,
                    )
                )
                for call in round_tool_calls:
                    if call.name == "search":
                        search_calls += 1
                    yield AgentEvent(
                        "tool_call",
                        {"id": call.id, "name": call.name, "arguments": call.arguments},
                    )
                    result_dict = self._execute_tool(call, ctx)
                    summary = _summarize_tool_result(call.name, result_dict)
                    yield AgentEvent(
                        "tool_result",
                        {"id": call.id, "name": call.name, "summary": summary},
                    )
                    # Push the cumulative citation snapshot to the UI
                    # immediately after a successful search, so [N] badges
                    # in the soon-to-stream answer can resolve live.
                    if call.name == "search" and ctx.citations:
                        live_cits = _build_citations(
                            self._session, self._project_id, ctx.citations
                        )
                        yield AgentEvent(
                            "citations",
                            {
                                "citations": [
                                    c.model_dump(mode="json") for c in live_cits
                                ]
                            },
                        )
                    tool_events.append(
                        {
                            "id": call.id,
                            "name": call.name,
                            "arguments": call.arguments,
                            "summary": summary,
                        }
                    )
                    body = json.dumps(result_dict)
                    if len(body) > MAX_TOOL_RESULT_CHARS:
                        body = body[: MAX_TOOL_RESULT_CHARS] + ' …(truncated)"}'
                    conv.append(
                        LlmMessage(
                            role="tool",
                            content=body,
                            tool_call_id=call.id,
                            tool_name=call.name,
                        )
                    )
                continue  # next iteration: model sees tool results

            # Text-only round (no tool calls). Two sub-cases:
            # 1. Pre-search → silently coach. We didn't live-stream this
            #    round (can_stream_live was false), so no UI reset needed.
            # 2. Otherwise → this IS the final answer; commit + done.
            if not can_stream_live:
                log.info(
                    "chat agent: model tried to answer without search; "
                    "coaching (buffered %d chars, not shown)",
                    len(round_text),
                )
                coached_for_search = True
                conv.append(
                    LlmMessage(
                        role="user",
                        content=(
                            "Before answering, you MUST call the `search` tool "
                            "at least once with a broad query about the user's "
                            "question. Citations cannot be rendered without "
                            "search results. Call `search` now, then answer."
                        ),
                    )
                )
                continue

            committed_text_parts.append(round_text)
            full_text = "".join(committed_text_parts)
            citations = _build_citations(self._session, self._project_id, ctx.citations)
            yield AgentEvent(
                "done",
                {
                    "full_text": full_text,
                    "citations": [c.model_dump(mode="json") for c in citations],
                    "tool_events": tool_events,
                },
            )
            return

        # Hit iteration cap. Stream a graceful final note so the user
        # isn't left hanging. Use the buffered (non-streaming) path here
        # — there's no model call, just a static string.
        warning = (
            "I gathered some information but couldn't fully complete the "
            "research within the iteration budget. Here's what I found so far. "
            "Try asking again with a more specific question if you need more."
        )
        yield AgentEvent("text_chunk", {"text": warning})
        committed_text_parts.append(warning)
        citations = _build_citations(self._session, self._project_id, ctx.citations)
        yield AgentEvent(
            "done",
            {
                "full_text": "".join(committed_text_parts),
                "citations": [c.model_dump(mode="json") for c in citations],
                "tool_events": tool_events,
            },
        )

    # --- internals ---

    def _execute_tool(self, call: ToolCall, ctx: ToolContext) -> dict[str, Any]:
        handler = TOOL_HANDLERS.get(call.name)
        if handler is None:
            return {"error": f"unknown tool: {call.name}"}
        try:
            return handler(ctx, call.arguments)
        except Exception as e:  # noqa: BLE001
            log.exception("tool %s failed", call.name)
            return {"error": str(e)}


# --- module helpers ---


def _summarize_tool_result(name: str, result: dict[str, Any]) -> str:
    """One-line human-readable summary of a tool result for the UI strip
    (and for tool_events persistence). Don't dump the full body — that's
    only for the model."""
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
        n = len(result.get("chunks", []))
        return f"{n} chunks"
    return "ok"


def _build_citations(
    session: Session, project_id: UUID, hits: list
) -> list[CitationDTO]:
    """Build the citations array consumed by the UI. Position N in the
    output corresponds 1:1 with the `id: N+1` value the agent's search
    tool exposed to the model (see chat_tools.tool_search). NO dedup
    by chunk_id — the model may legitimately cite the same chunk via
    two different positions (returned by two different search calls),
    and breaking that index alignment would silently drop badges."""
    if not hits:
        return []
    files_repo = FileRepository(session)
    file_ids = list({h.file_id for h in hits})
    files = {f.id: f for f in files_repo.find_many_by_ids(file_ids)}
    _ = StoreRepository  # silence linter — keeping import for future filter use
    out: list[CitationDTO] = []
    for h in hits:
        f = files.get(h.file_id)
        out.append(
            CitationDTO(
                chunk_id=h.chunk_id,
                file_id=h.file_id,
                store_file_id=h.store_file_id,
                filename=f.filename if f else "",
                folder_path=f.folder_path if f else "/",
                page_no=h.page_no,
                content=h.content,
                score=h.score,
            )
        )
    return out
