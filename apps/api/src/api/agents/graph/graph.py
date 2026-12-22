"""StateGraph wiring + compile.

Two engines. The default "loop" engine is orchestrator → synthesizer:
the model chooses its own retrieval steps (see orchestrator.py). The
fixed-route engine below is kept temporarily behind CHAT_ENGINE=fixed
for comparison and will be removed.

Fixed-route topology (driven by `Plan.intent`):

  specific_fact, follow_up:
      planner → searcher → synthesizer

  overview, comparison:
      planner → walker → searcher → deep_diver → synthesizer
      (walker maps the corpus, searcher provides citable [N] hits,
       deep_diver adds citable passages from top files)

  deep_dive:
      planner → searcher → deep_diver → synthesizer
      (searcher locates the named doc + provides citations,
       deep_diver reads it in full)

  continue_answer:
      planner → synthesizer (reuse the stopped answer's saved passages)

  no_op:
      planner → synthesizer
      (chitchat / already-answered; synthesizer replies directly)

The conditional edges read `state.plan.intent` and `state.evidence` to
make routing decisions. There is no LLM-driven routing — every edge is
deterministic given the typed state.

Thinking mode: passed through state to the synthesizer's chat-model
factory. Other nodes ignore it (planner is a single block-and-show
JSON call; specialists don't reason free-form).
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from api.agents.graph.orchestrator import orchestrator_node
from api.agents.graph.planner import planner_node
from api.agents.graph.specialists import (
    deep_diver_node,
    searcher_node,
    walker_node,
)
from api.agents.graph.state import AgentState
from api.agents.graph.synthesizer import synthesizer_node


# --- routing functions -----------------------------------------------


def _route_after_planner(state: AgentState) -> str:
    """Pick the first specialist (or skip straight to synthesis) based
    on the planner's intent."""
    if state.plan is None:
        return "searcher"  # defensive — planner failure already coerced to specific_fact
    intent = state.plan.intent
    if intent == "continue_answer":
        return (
            "synthesizer" if state.interrupted_answer is not None and state.evidence else "searcher"
        )
    if intent in ("specific_fact", "follow_up"):
        return "searcher"
    if intent in ("overview", "comparison"):
        return "walker"
    if intent == "deep_dive":
        return "searcher"  # then on to deep_diver via _route_after_searcher
    # no_op
    return "synthesizer"


def _route_after_walker(state: AgentState) -> str:
    """After the walker has mapped the corpus, run a searcher to gather
    ranked passages before the deep_diver adds citable full-file reading."""
    return "searcher"


def _route_after_searcher(state: AgentState) -> str:
    """If the planner's intent calls for a deep dive AND the corpus has
    files to read (walker surfaced them, or the search itself surfaced
    a dominant file), continue to deep_diver. Otherwise straight to
    synthesizer."""
    if state.plan is None:
        return "synthesizer"
    intent = state.plan.intent
    if intent in ("overview", "comparison", "deep_dive"):
        return "deep_diver"
    return "synthesizer"


# --- compile ---------------------------------------------------------


def build_graph():
    """Construct + compile the chat agent graph. Called once per
    `GraphChatAgent` instance — compilation is cheap (no model calls,
    just topology validation)."""
    g = StateGraph(AgentState)

    g.add_node("planner", planner_node)
    g.add_node("walker", walker_node)
    g.add_node("searcher", searcher_node)
    g.add_node("deep_diver", deep_diver_node)
    g.add_node("synthesizer", synthesizer_node)

    g.add_edge(START, "planner")
    g.add_conditional_edges(
        "planner",
        _route_after_planner,
        {
            "searcher": "searcher",
            "walker": "walker",
            "synthesizer": "synthesizer",
        },
    )
    g.add_conditional_edges(
        "walker",
        _route_after_walker,
        {"searcher": "searcher"},
    )
    g.add_conditional_edges(
        "searcher",
        _route_after_searcher,
        {
            "deep_diver": "deep_diver",
            "synthesizer": "synthesizer",
        },
    )
    g.add_edge("deep_diver", "synthesizer")
    g.add_edge("synthesizer", END)

    return g.compile()


def build_loop_graph():
    """The loop engine: the orchestrator's model-directed research, then
    the synthesizer streams the answer from its numbered sources."""
    g = StateGraph(AgentState)
    g.add_node("orchestrator", orchestrator_node)
    g.add_node("synthesizer", synthesizer_node)
    g.add_edge(START, "orchestrator")
    g.add_edge("orchestrator", "synthesizer")
    g.add_edge("synthesizer", END)
    return g.compile()


# Compile once at import time. The graph is stateless w.r.t. requests —
# all per-request data flows through AgentState + RunnableConfig.
# COMPILED_GRAPH is the previous fixed-route engine, kept only for
# comparison behind CHAT_ENGINE=fixed.
COMPILED_GRAPH = build_graph()
LOOP_GRAPH = build_loop_graph()
