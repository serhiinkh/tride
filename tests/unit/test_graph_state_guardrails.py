from __future__ import annotations

import operator
from types import SimpleNamespace
from uuid import uuid4

import api.agents.graph.specialists as specialists
from api.agents.graph.specialists import (
    DEEP_DIVE_CHUNKS_PER_FILE,
    DEEP_DIVE_MAX_FILES,
    SEARCHER_TOP_K,
    WALKER_FILE_LIST_LIMIT,
    deep_diver_node,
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


def test_deep_diver_skips_unready_and_empty_files(monkeypatch) -> None:
    project_id = uuid4()
    in_progress_id = uuid4()
    empty_completed_id = uuid4()
    ready_id = uuid4()
    called_file_ids: list[str] = []

    class FakeFileService:
        def __init__(self, session) -> None:
            self.session = session

        def get(self, project_id, file_id):
            statuses = {
                in_progress_id: "in_progress",
                empty_completed_id: "completed",
                ready_id: "completed",
            }
            return SimpleNamespace(
                attachments=[SimpleNamespace(status=statuses[file_id])],
            )

        def list_chunks(self, *, project_id, file_id, limit, active_only):
            return [SimpleNamespace()] if file_id == ready_id else []

    def fake_run_tool(ctx, name, args, *, call_id, tool_events, writer):
        called_file_ids.append(args["file_id"])
        return {
            "file_id": args["file_id"],
            "chunks": [{"ordinal": 0, "page_no": None, "content": "Ready content"}],
        }

    monkeypatch.setattr(specialists, "FileService", FakeFileService)
    monkeypatch.setattr(specialists, "run_tool", fake_run_tool)

    state = AgentState(
        project_id=project_id,
        user_message="Give me an overview",
        evidence=[
            Evidence(
                source_node="walker",
                raw_chunks=[
                    {
                        "files": {
                            "files": [
                                {"id": str(in_progress_id)},
                                {"id": str(empty_completed_id)},
                                {"id": str(ready_id)},
                            ]
                        }
                    }
                ],
            )
        ],
    )

    result = deep_diver_node(
        state,
        {"configurable": {"session": object()}},
        lambda _: None,
    )

    assert called_file_ids == [str(ready_id)]
    assert result["evidence"][0].raw_chunks[0]["file_id"] == str(ready_id)


def _state() -> AgentState:
    return AgentState(project_id=uuid4(), user_message="What changed?")
