"""StateGraph wiring + compile.

Chat is two nodes: orchestrator → synthesizer. The orchestrator routes
the message and runs model-directed research (see orchestrator.py), then
the synthesizer streams the answer from its numbered sources.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from api.agents.graph.orchestrator import orchestrator_node
from api.agents.graph.state import AgentState
from api.agents.graph.synthesizer import synthesizer_node


def build_graph():
    """Construct + compile the chat agent graph. Compilation is cheap (no
    model calls, just topology validation)."""
    g = StateGraph(AgentState)
    g.add_node("orchestrator", orchestrator_node)
    g.add_node("synthesizer", synthesizer_node)
    g.add_edge(START, "orchestrator")
    g.add_edge("orchestrator", "synthesizer")
    g.add_edge("synthesizer", END)
    return g.compile()


# Compile once at import time. The graph is stateless w.r.t. requests —
# all per-request data flows through AgentState + RunnableConfig.
COMPILED_GRAPH = build_graph()
