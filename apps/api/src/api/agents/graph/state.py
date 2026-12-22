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
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from api.agents.types import InterruptedAnswer
from engine.dto import CitationDTO, ToolEventDTO


Intent = Literal[
    "specific_fact",  # name lookup, definitional Q ("who is X")
    "overview",  # corpus-level summary ("what's this project about")
    "deep_dive",  # one named document
    "comparison",  # comparing 2+ things
    "follow_up",  # refers back to the previous turn
    "continue_answer",  # finish a stopped answer using its saved evidence
    "no_op",  # chitchat / already-answered
]


class Plan(BaseModel):
    """The planner's output — drives all subsequent routing.

    Specialists read `target_label` and `budget_tool_calls`; the graph's
    conditional edges read `intent`. `rationale` is logged but not used
    for routing — debug aid for when a question gets misclassified."""

    intent: Intent
    sub_tasks: list[str] = Field(default_factory=list)
    target_label: str | None = None
    budget_tool_calls: int = 5
    rationale: str = ""


class Evidence(BaseModel):
    """One specialist's contribution to the final answer.

    `citations` are the CitationDTOs the synthesizer can cite as `[N]`
    (cumulative position in the shared registry). The synthesizer reads
    factual content from these snapshots. `raw_chunks` carries walker
    navigation and specialist handoff payloads. Kept as plain dicts so
    Pydantic doesn't force every node to define a schema for every
    payload shape."""

    source_node: str  # "searcher" / "walker" / "deep_diver"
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
    # `prior_messages` is the rendered conversation the planner +
    # synthesizer see (one entry per past turn, role+content). Kept as
    # plain dicts so the state stays Pydantic-friendly without
    # depending on engine.providers.LlmMessage (a non-Pydantic
    # dataclass). The runner builds these from ChatMessage rows.
    prior_messages: list[dict[str, str]] = Field(default_factory=list)
    thinking: bool = False
    interrupted_answer: InterruptedAnswer | None = None
    # Saved passages from recent answers, in their saved order. The loop
    # engine numbers them first so follow-ups can reuse them without a
    # new search. Snapshots were stored under the chat's ownership checks.
    carried_citations: list[CitationDTO] = Field(default_factory=list)

    # --- set by the orchestrator (loop engine) ---
    # Guidance for the answer step: what the model asked for, and what
    # research could not cover. Context only, never a citable source.
    research_notes: str = ""

    # --- set by planner ---
    plan: Plan | None = None

    # --- set by specialists (one or more contribute) ---
    # Annotated with `operator.add` so a node returning {"evidence": [ev]}
    # APPENDS to the running list instead of replacing it. The runner
    # creates a fresh AgentState for each user message, so this only
    # accumulates within one graph run, not across an entire chat.
    # Critical for the walker → deep_diver chain — without the reducer,
    # the second node's update would wipe the first's contribution.
    evidence: Annotated[list[Evidence], operator.add] = Field(default_factory=list)

    # --- set by synthesizer ---
    answer_text: str = ""

    # Side-channel for the runner. Nodes append a ToolEventDTO each time
    # they invoke a tool; runner emits these as SSE `tool_call` /
    # `tool_result` events and persists the joined list on the assistant
    # message so the UI's tool-call strip survives a reload. Like
    # evidence, this is per-run state initialized fresh by the runner.
    tool_events: Annotated[list[ToolEventDTO], operator.add] = Field(default_factory=list)
