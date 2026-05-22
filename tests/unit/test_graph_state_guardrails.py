from __future__ import annotations

import operator
from uuid import uuid4

from api.agents.graph.specialists import (
    DEEP_DIVE_CHUNKS_PER_FILE,
    DEEP_DIVE_MAX_FILES,
    SEARCHER_TOP_K,
    WALKER_FILE_LIST_LIMIT,
)
from api.agents.graph.state import AgentState, Evidence
from api.services.chat_service import _HISTORY_WINDOW, _REWRITE_HISTORY_WINDOW


def test_graph_single_turn_caps_remain_bounded() -> None:
    assert SEARCHER_TOP_K <= 10
    assert WALKER_FILE_LIST_LIMIT <= 50
    assert DEEP_DIVE_MAX_FILES <= 5
    assert DEEP_DIVE_CHUNKS_PER_FILE <= 30
    assert _REWRITE_HISTORY_WINDOW < _HISTORY_WINDOW <= 10


def test_graph_accumulators_are_fresh_per_run() -> None:
    assert operator.add in AgentState.model_fields["evidence"].metadata
    assert operator.add in AgentState.model_fields["tool_events"].metadata

    first = _state()
    second = _state()

    first.evidence.append(Evidence(source_node="searcher"))

    assert len(first.evidence) == 1
    assert second.evidence == []
    assert first.evidence is not second.evidence


def _state() -> AgentState:
    return AgentState(project_id=uuid4(), user_message="What changed?")
