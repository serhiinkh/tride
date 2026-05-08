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
from engine.providers.base import LLMProvider, LlmMessage, ToolCall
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
        llm: LLMProvider | None = None,
    ) -> None:
        self._project_id = project_id
        self._session = session
        self._history_lines = history_lines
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

        for iteration in range(MAX_ITERATIONS):
            try:
                text, tool_calls = self._llm.generate_with_tools(
                    _SYSTEM_PROMPT, conv, TOOL_SPECS
                )
            except Exception as e:  # noqa: BLE001
                log.exception(
                    "chat agent: LLM call failed at iteration %d", iteration
                )
                yield AgentEvent("error", {"message": str(e)})
                return

            if tool_calls:
                # Record the assistant turn (with calls but no text) so the
                # next round's prompt has the full conversation.
                conv.append(LlmMessage(role="assistant", content="", tool_calls=tool_calls))
                for call in tool_calls:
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
                continue  # next iteration: model sees tool results, decides next move

            # Model returned text — wants to terminate. Enforce the
            # search-at-least-once rule before letting it: send a synthetic
            # tool result coaching the model to call search, then loop.
            # One-shot coaching only — if the model re-asserts a non-search
            # answer after coaching, ship it.
            if search_calls == 0 and not coached_for_search:
                log.info(
                    "chat agent: model tried to answer without search; coaching to retry"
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

            # Got final text. Stream it to the client. Gemini's
            # function-calling response is buffered (no native streaming
            # mid-call), so we emulate streaming by chunking the text.
            full_text = text or ""
            for piece in _stream_chunks(full_text):
                yield AgentEvent("text_chunk", {"text": piece})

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

        # Hit iteration cap. Emit a graceful final answer based on what
        # we already have, so the user isn't left without a response.
        warning = (
            "I gathered some information but couldn't fully complete the "
            "research within the iteration budget. Here's what I found so far. "
            "Try asking again with a more specific question if you need more."
        )
        for piece in _stream_chunks(warning):
            yield AgentEvent("text_chunk", {"text": piece})
        citations = _build_citations(self._session, self._project_id, ctx.citations)
        yield AgentEvent(
            "done",
            {
                "full_text": warning,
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


def _stream_chunks(text: str, chunk_size: int = 60) -> Iterator[str]:
    """Split a finished string into pseudo-stream chunks so the client
    sees gradual rendering. Word-aware splitting avoids tearing words
    in half."""
    if not text:
        return
    words = text.split(" ")
    buf = ""
    for w in words:
        if buf and len(buf) + 1 + len(w) > chunk_size:
            yield buf
            buf = w
        else:
            buf = f"{buf} {w}".lstrip()
    if buf:
        yield buf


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
    """Same shape ChatService.send_message used to build. Deduplicates
    consecutive citations by chunk_id (the ordering already follows
    iteration / score so dups are rare; this is just safety)."""
    if not hits:
        return []
    files_repo = FileRepository(session)
    file_ids = list({h.file_id for h in hits})
    files = {f.id: f for f in files_repo.find_many_by_ids(file_ids)}
    # Stores not currently used in CitationDTO but harmless to fetch.
    _ = StoreRepository  # silence linter — keeping import for future filter use
    out: list[CitationDTO] = []
    seen: set = set()
    for h in hits:
        if h.chunk_id in seen:
            continue
        seen.add(h.chunk_id)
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
