"""Typed state shared across graph nodes.

The state is the contract between nodes. A node mutates its slice of
the state and returns a partial dict that LangGraph merges in. Pydantic
catches type mismatches at compile time; tracebacks show real types.

Citation indexing strategy: each Evidence carries the CitationDTOs the
node produced. The runner concatenates them (in node-execution order)
to form the cumulative `[N]` array the synthesizer cites against and
the UI renders. Same indexing scheme the monolithic agent used — just
distributed across nodes.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, Field

from api.agents.types import InterruptedAnswer
from engine.dto import CitationDTO, FileDraftDTO, FileProposalDTO, ToolEventDTO


class Evidence(BaseModel):
    """Research output handed to the answer step.

    `citations` are the CitationDTOs the synthesizer can cite as `[N]`
    (cumulative position in the shared registry). The synthesizer reads
    factual content from these snapshots. `raw_chunks` carries navigation
    payloads (file and folder lists), kept as plain dicts."""

    source_node: str  # "research" (citable) or "navigation" (context only)
    summary: str = ""
    citations: list[CitationDTO] = Field(default_factory=list)
    raw_chunks: list[dict[str, Any]] = Field(default_factory=list)


class AgentState(BaseModel):
    """The full graph state. Inputs are set by the runner before the
    first node fires; the rest is filled progressively as nodes execute."""

    # --- inputs (set by runner) ---
    project_id: UUID
    user_message: str
    history_lines: list[str] = Field(default_factory=list)
    # `prior_messages` is the rendered conversation the orchestrator +
    # synthesizer see (one entry per past turn, role+content). Kept as
    # plain dicts so the state stays Pydantic-friendly without
    # depending on engine.providers.LlmMessage (a non-Pydantic
    # dataclass). The runner builds these from ChatMessage rows.
    prior_messages: list[dict[str, str]] = Field(default_factory=list)
    thinking: bool = False
    interrupted_answer: InterruptedAnswer | None = None
    # Saved passages from recent answers, in their saved order. The
    # orchestrator numbers them first so follow-ups can reuse them without a
    # new search. Snapshots were stored under the chat's ownership checks.
    carried_citations: list[CitationDTO] = Field(default_factory=list)

    # --- set by the orchestrator ---
    # Guidance for the answer step: what the model asked for, and what
    # research could not cover. Context only, never a citable source.
    research_notes: str = ""
    # File changes prepared in this answer, waiting for the person to confirm.
    proposals: list[FileProposalDTO] = Field(default_factory=list)
    # New files prepared in this answer, which the person can create.
    drafts: list[FileDraftDTO] = Field(default_factory=list)
    # Results of looking up existing suggested updates, one per call.
    suggestion_lists: list[dict[str, Any]] = Field(default_factory=list)

    # --- set by the orchestrator ---
    # Annotated with `operator.add` so a node returning {"evidence": [ev]}
    # APPENDS to the running list instead of replacing it. The runner
    # creates a fresh AgentState for each user message, so this only
    # accumulates within one graph run, not across an entire chat.
    evidence: Annotated[list[Evidence], operator.add] = Field(default_factory=list)

    # --- set by synthesizer ---
    answer_text: str = ""

    # Side-channel for the runner. Nodes append a ToolEventDTO each time
    # they invoke a tool; runner emits these as SSE `tool_call` /
    # `tool_result` events and persists the joined list on the assistant
    # message so the UI's tool-call strip survives a reload. Like
    # evidence, this is per-run state initialized fresh by the runner.
    tool_events: Annotated[list[ToolEventDTO], operator.add] = Field(default_factory=list)
