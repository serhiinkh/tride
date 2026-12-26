"""Passage identity and citation numbering across evidence and delivery."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.agents import chat_tools
from api.agents.graph import runner, synthesizer
from api.agents.graph.citations import collect_citations
from api.agents.graph.state import AgentState, Evidence
from engine.dto import CitationDTO


def _citation(file_id, page, content):
    return CitationDTO(
        chunk_id=uuid4(),
        file_id=file_id,
        store_file_id=uuid4(),
        filename="orion.pdf",
        page_no=page,
        content=content,
        score=0.01,
    )


def _state():
    file_id = uuid4()
    owner = _citation(file_id, 1, "Maya Chen is the pilot owner.")
    incident = _citation(file_id, 2, "Escalate to Samir Patel, then inform the pilot owner.")
    return AgentState(
        project_id=uuid4(),
        user_message="Who should be informed?",
        prior_messages=[{"role": "assistant", "content": "Unverified name [99]."}],
        evidence=[
            Evidence(
                source_node="searcher",
                citations=[owner],
                raw_chunks=[{"content": "Wrong raw body"}, {"content": "Extra raw body"}],
            ),
            Evidence(source_node="deep_diver", citations=[incident]),
        ],
    )


def test_prompt_uses_citation_snapshots_and_global_positions():
    state = _state()
    prompt = synthesizer._build_user_prompt(state)
    assert "[1] <document id=test>\norion.pdf p.1: Maya Chen" in prompt
    assert "[2] <document id=test>\norion.pdf p.2: Escalate to Samir Patel" in prompt
    assert "Wrong raw body" not in prompt and "Extra raw body" not in prompt
    assert "[99]" not in prompt
    assert collect_citations(state.evidence) == collect_citations(
        [e.model_dump(mode="json") for e in state.evidence]
    )


def test_prompt_budget_keeps_registry_positions_without_using_uncitable_background(monkeypatch):
    state = _state()
    monkeypatch.setattr(synthesizer, "_MAX_EVIDENCE_CHARS", 100)
    prompt = synthesizer._build_user_prompt(state)
    assert (
        "[1] <document id=test>\norion.pdf" in prompt
        and "[2] <document id=test>\norion.pdf" not in prompt
    )
    assert len(collect_citations(state.evidence)) == 2
    state.evidence = [Evidence(source_node="deep_diver", raw_chunks=[{"content": "No source ID"}])]
    assert "No source ID" not in synthesizer._build_user_prompt(state)


@pytest.mark.parametrize("serialized", [False, True])
def test_streamed_and_terminal_citations_match_before_answer(monkeypatch, serialized):
    state = _state()
    monkeypatch.setattr(synthesizer, "_use_direct_provider", lambda: True)
    monkeypatch.setattr(
        synthesizer,
        "get_llm_provider",
        lambda: SimpleNamespace(stream=lambda system, prompt: iter(["Inform Maya Chen [1][2]."])),
    )

    def stream(initial, **kwargs):
        events = []
        result = synthesizer.synthesizer_node(state, events.append)
        for event in events:
            yield "custom", event
        yield (
            "values",
            {
                **result,
                "evidence": [e.model_dump(mode="json") for e in state.evidence]
                if serialized
                else state.evidence,
            },
        )

    monkeypatch.setattr(runner, "COMPILED_GRAPH", SimpleNamespace(stream=stream))
    agent = runner.GraphChatAgent(project_id=state.project_id, session=object(), history_lines=[])
    events = list(agent.run([], state.user_message))
    assert [e.kind for e in events] == ["citations", "text_chunk", "done"]
    assert events[0].data["citations"] == events[-1].data["citations"]
    assert [c["page_no"] for c in events[-1].data["citations"]] == [1, 2]
    assert events[-1].data["full_text"] == "Inform Maya Chen [1][2]."


def test_deep_read_tool_preserves_source_ids_and_project_scope(monkeypatch):
    project_id, file_id = uuid4(), uuid4()
    chunk = SimpleNamespace(
        id=uuid4(),
        file_id=file_id,
        store_id=uuid4(),
        store_file_id=uuid4(),
        ordinal=3,
        page_no=2,
        content="Incident passage",
    )
    calls = []
    monkeypatch.setattr(
        chat_tools,
        "FileService",
        lambda session: SimpleNamespace(
            list_chunks=lambda **kwargs: calls.append(kwargs) or [chunk]
        ),
    )
    result = chat_tools.tool_get_file_chunks(
        SimpleNamespace(session=object(), project_id=project_id),
        {"file_id": str(file_id), "limit": 30},
    )
    assert calls == [
        {"project_id": project_id, "file_id": file_id, "limit": 30, "active_only": True}
    ]
    assert result["chunks"][0]["chunk_id"] == str(chunk.id)
    assert result["chunks"][0]["store_file_id"] == str(chunk.store_file_id)
    assert result["chunks"][0]["page_no"] == 2
