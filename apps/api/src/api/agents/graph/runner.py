"""GraphChatAgent — the public surface chat_service.py instantiates.

Drop-in replacement for the (deleted in Phase G) monolithic
`ChatAgent`. Same constructor signature, same `run()` shape, same
`AgentEvent` stream out — `chat_service.send_message_stream` doesn't
care which agent produced the events.

Translation strategy:

The compiled graph is driven via `compiled.stream(state, config,
stream_mode=["custom", "messages", "updates"])`. The runner consumes
the resulting `(mode, payload)` tuples and yields:

  - `mode == "custom"` (StreamWriter payloads from specialist nodes):
      payload `{"event": "tool_call", ...}`   → AgentEvent("tool_call",  ...)
      payload `{"event": "tool_result", ...}` → AgentEvent("tool_result", ...)
      payload `{"event": "citations", ...}`   → AgentEvent("citations",  ...)

  - `mode == "messages"` (LangChain chat-model streaming chunks):
      filter to `metadata.langgraph_node == "synthesizer"` so only the
      final-answer stream becomes AgentEvent("text_chunk", ...) — the
      planner's JSON output is internal scaffolding the user shouldn't
      see streamed.

  - `mode == "updates"` (per-node state deltas):
      track the synthesizer's `answer_text` so the terminal `done`
      event carries the full answer + accumulated citations.

After the iterator drains, the runner emits a final
`AgentEvent("done", {full_text, citations, tool_events})`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.agents.graph.graph import COMPILED_GRAPH, LOOP_GRAPH
from api.agents.graph.state import AgentState
from api.agents.graph.stream_content import answer_text as _extract_text
from api.agents.types import AgentEvent, InterruptedAnswer
from api.agents.graph.citations import collect_citations
from engine.providers.cancellation import GenerationCancelled, check_cancelled
from engine.config import get_settings
from engine.dto import CitationDTO
from engine.providers.base import LlmMessage, LLMProvider

log = logging.getLogger(__name__)


class GraphChatAgent:
    """Public surface: same constructor + run() shape as the deleted
    monolithic ChatAgent. chat_service.py instantiates this directly."""

    def __init__(
        self,
        *,
        project_id: UUID,
        session: Session,
        history_lines: list[str],
        thinking: bool = False,
        llm: LLMProvider | None = None,
        interrupted_answer: InterruptedAnswer | None = None,
        carried_citations: list[CitationDTO] | None = None,
    ) -> None:
        # `llm` is accepted for signature parity with the monolithic
        # agent (it threaded a custom provider through for tests).
        # The graph nodes pull their providers from get_settings()
        # directly, so this kwarg is currently ignored — kept on the
        # signature so tests + chat_service don't have to change.
        self._project_id = project_id
        self._session = session
        self._history_lines = history_lines
        self._thinking = thinking
        self._interrupted_answer = interrupted_answer
        self._carried_citations = carried_citations or []
        self._llm = llm  # noqa: F841 — see comment

    def run(
        self,
        prior_messages: list[LlmMessage],
        user_message: str,
    ) -> Iterator[AgentEvent]:
        """Drive one user message through the graph. Yields events as
        they arrive from the compiled graph."""
        initial_state = AgentState(
            project_id=self._project_id,
            user_message=user_message,
            history_lines=self._history_lines,
            prior_messages=_llm_messages_to_dicts(prior_messages),
            thinking=self._thinking,
            interrupted_answer=self._interrupted_answer,
            carried_citations=self._carried_citations,
        )
        loop_engine = get_settings().chat_engine == "loop"
        graph = LOOP_GRAPH if loop_engine else COMPILED_GRAPH

        # `configurable` is how per-request data (DB session) flows
        # through to nodes. RunnableConfig is the canonical mechanism;
        # nodes fetch via `config["configurable"]["session"]`.
        config: dict[str, Any] = {"configurable": {"session": self._session}}

        # Track the running cumulative citation array across all nodes.
        # Each `citations` event we emit is the latest snapshot; the
        # final `done` event includes the same array for persistence.
        cumulative_citations: list[dict[str, Any]] = []
        full_text_parts: list[str] = []
        # Persisted ToolEventDTOs come from the final state's tool_events.
        # We reconstruct from custom-mode payloads as a fallback in case
        # the graph terminates mid-flight.
        live_tool_events: list[dict[str, Any]] = []
        final_state: dict[str, Any] | None = None

        stopped = False
        try:
            check_cancelled()
            for mode, payload in graph.stream(
                initial_state,
                config=config,
                stream_mode=["custom", "messages", "updates", "values"],
            ):
                if mode == "custom":
                    event = _from_custom(payload)
                    if event is None:
                        continue
                    if event.kind == "text_chunk":
                        text = event.data["text"]
                        full_text_parts.append(text)
                    elif event.kind == "tool_call":
                        live_tool_events.append(
                            {
                                "id": event.data["id"],
                                "name": event.data["name"],
                                "arguments": event.data.get("arguments", {}),
                                "summary": "",  # filled by tool_result
                            }
                        )
                    elif event.kind == "tool_result":
                        # Patch the matching tool_call entry's summary
                        # so the persisted log mirrors what we streamed.
                        for te in live_tool_events:
                            if te["id"] == event.data["id"]:
                                te["summary"] = event.data["summary"]
                                te["result"] = event.data.get("result")
                                break
                    elif event.kind == "thought":
                        thought = next(
                            (te for te in live_tool_events if te["id"] == event.data["id"]), None
                        )
                        if thought is None:
                            thought = {
                                "id": event.data["id"],
                                "name": "thought",
                                "arguments": {},
                                "summary": "",
                            }
                            live_tool_events.append(thought)
                        thought["summary"] += event.data["text"]
                    elif event.kind == "citations":
                        cumulative_citations = event.data["citations"]
                    yield event

                elif mode == "messages":
                    # payload is (chunk, metadata)
                    chunk, metadata = payload
                    if metadata.get("langgraph_node") != "synthesizer":
                        # Skip planner chunks etc. — not user-facing.
                        continue
                    text = _extract_text(chunk)
                    if text:
                        full_text_parts.append(text)
                        yield AgentEvent("text_chunk", {"text": text})

                elif mode == "values":
                    # End-of-graph snapshot — full state we can use for
                    # the `done` event's payload.
                    final_state = payload

                # mode == "updates" intentionally ignored — we use
                # values for the terminal snapshot and messages for
                # per-token streaming.
        except GenerationCancelled:
            stopped = True
        except Exception as e:  # noqa: BLE001 — surface as terminal error
            log.exception("graph: agent run failed")
            yield AgentEvent("error", {"message": str(e)})
            return

        # Build the terminal `done` event. Prefer state-derived data
        # when available (it's authoritative); fall back to streamed
        # accumulators if the graph ended without a final values frame.
        full_text = ""
        tool_events_payload: list[dict[str, Any]] = live_tool_events
        if final_state is not None and not stopped:
            answer = final_state.get("answer_text", "")
            if answer:
                full_text = answer
            persisted = final_state.get("tool_events")
            if persisted:
                tool_events_payload = [
                    te.model_dump(mode="json") if hasattr(te, "model_dump") else te
                    for te in persisted
                ]
            # Final cumulative citations come from concatenating the
            # evidence's citations in node-execution order.
            ev_list = final_state.get("evidence") or []
            cumulative_citations = [
                citation.model_dump(mode="json") for citation in collect_citations(ev_list)
            ]

        if not full_text:
            full_text = "".join(full_text_parts)

        # Defensive: strip [N] markers that don't correspond to a real
        # citation. The synthesizer's prompt forbids inventing numbers,
        # but Gemini Flash will occasionally still emit phantom [N]
        # markers (especially when no citable evidence was gathered, or
        # when the planner mis-classified to no_op and the synthesizer
        # ran with no specialist evidence at all). A phantom marker
        # renders as a broken badge; better to delete it before the
        # answer reaches the UI + DB.
        full_text = _strip_phantom_citations(full_text, len(cumulative_citations))

        yield AgentEvent(
            "done",
            {
                "full_text": full_text,
                "stopped": stopped,
                "citations": cumulative_citations,
                "tool_events": tool_events_payload,
            },
        )


# --- module-level helpers --------------------------------------------


def _from_custom(payload: Any) -> AgentEvent | None:
    """Map a `stream_mode='custom'` payload to an AgentEvent.

    All payloads carry an `event` key naming the kind (set by
    `tools.run_tool`). Anything without that key is ignored — keeps
    the runner robust to nodes adding ad-hoc custom events later that
    we don't yet know how to surface."""
    if not isinstance(payload, dict):
        return None
    kind = payload.get("event")
    if kind not in ("text_chunk", "tool_call", "tool_result", "citations", "thought"):
        return None
    data = {k: v for k, v in payload.items() if k != "event"}
    return AgentEvent(kind, data)


_CITATION_RE = re.compile(r"\[(\d+)\]")
# Matches leaked source-node annotations like `[walker: AI Pipeline.docx]`,
# `[deep_diver: ...]`, `[searcher: ...]`. The synthesizer's prompt
# explicitly forbids these, but Gemini will occasionally still emit them
# by mirroring the section-header pattern in the evidence. Strip
# defensively. Anchored on the known node names to avoid eating
# legitimate user prose like `[note: ...]`.
_LEAKED_LABEL_RE = re.compile(
    r"\s*\[(?:walker|searcher|deep_diver)\b[^\]]*\]",
    re.IGNORECASE,
)
_PUNCT_TIDY_RE = re.compile(r"\s+([.,;:!?])")
_DOUBLE_SPACE_RE = re.compile(r"  +")


def _strip_phantom_citations(text: str, valid_count: int) -> str:
    """Remove `[N]` markers where N is outside the valid citation range
    [1, valid_count] AND any `[walker: ...]` / `[deep_diver: ...]` /
    `[searcher: ...]` source-node labels the model leaked from the
    evidence section headers. Tidies up the whitespace artifacts left
    behind (space before punctuation, double spaces)."""
    if not text:
        return text

    def _replace_phantom(m: re.Match[str]) -> str:
        n = int(m.group(1))
        return m.group(0) if 1 <= n <= valid_count else ""

    cleaned = _CITATION_RE.sub(_replace_phantom, text)
    cleaned = _LEAKED_LABEL_RE.sub("", cleaned)
    cleaned = _PUNCT_TIDY_RE.sub(r"\1", cleaned)
    cleaned = _DOUBLE_SPACE_RE.sub(" ", cleaned)
    return cleaned


def _llm_messages_to_dicts(messages: list[LlmMessage]) -> list[dict[str, str]]:
    """Convert engine.providers LlmMessage list to plain {role,content}
    dicts for AgentState (which keeps the state Pydantic-friendly
    without depending on the dataclass)."""
    out: list[dict[str, str]] = []
    for m in messages:
        # Skip tool-role messages — the synthesizer doesn't need to
        # replay tool fan-out from prior turns.
        if m.role == "tool":
            continue
        out.append({"role": m.role, "content": m.content or ""})
    return out
