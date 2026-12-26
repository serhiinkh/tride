"""Continuing a stopped answer: saved passages are reused, and both the
research loop and the answer step are told the last answer was stopped."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.agents.graph import orchestrator, synthesizer
from api.agents.graph.state import AgentState, Evidence
from api.agents.types import InterruptedAnswer
from api.services.chat_service import _interrupted_answer
from engine.dto import CitationDTO


@pytest.fixture
def interrupted():
    sources = [
        CitationDTO(
            chunk_id=uuid4(),
            file_id=uuid4(),
            store_file_id=uuid4(),
            filename="Handbook.pdf",
            content="The pilot launches on 18 March 2027.",
            page_no=1,
            score=0.01,
        ),
        CitationDTO(
            chunk_id=uuid4(),
            file_id=uuid4(),
            store_file_id=uuid4(),
            filename="Handbook.pdf",
            content="Pause after two Priority 1 incidents in 24 hours.",
            page_no=2,
            score=0.02,
        ),
    ]
    return InterruptedAnswer(
        question="Explain the launch and pause rules.",
        partial_answer="The pilot launches on 18",
        citations=[*sources, sources[0]],
    )


def test_saved_interrupted_pair_preserves_snapshot_positions(interrupted):
    question = SimpleNamespace(role="user", content=interrupted.question)
    answer = SimpleNamespace(
        role="assistant",
        status="stopped",
        content=interrupted.partial_answer,
        citations=[c.model_dump(mode="json") for c in interrupted.citations],
    )
    recovered = _interrupted_answer([question, answer])
    assert recovered == interrupted
    assert [c.page_no for c in recovered.citations] == [1, 2, 1]
    for change in [{"status": "completed"}, {"citations": []}, {"role": "user"}]:
        assert (
            _interrupted_answer([question, SimpleNamespace(**{**vars(answer), **change})]) is None
        )
    assert _interrupted_answer([answer]) is None
    assert _interrupted_answer([]) is None


def test_research_is_told_the_last_answer_was_stopped(interrupted):
    state = AgentState(
        project_id=uuid4(),
        user_message="Continue please",
        interrupted_answer=interrupted,
        carried_citations=interrupted.citations,
    )
    registry = orchestrator._Registry(list(state.carried_citations))
    prompt = orchestrator._initial_messages(state, registry)[-1].content
    assert "The user stopped the previous answer before it finished." in prompt
    assert (
        "[1] <document id=test>\nHandbook.pdf p.1: The pilot launches on 18 March 2027." in prompt
    )


def test_answer_prompt_lets_the_model_continue_without_repeating(interrupted):
    state = AgentState(
        project_id=uuid4(),
        user_message="Continue please",
        interrupted_answer=interrupted,
        evidence=[Evidence(source_node="research", citations=interrupted.citations)],
    )
    prompt = synthesizer._build_user_prompt(state)
    assert "The user stopped the previous answer before it finished." in prompt
    assert "without restarting or repeating completed sections" in prompt
    assert "not evidence" in prompt
    assert (
        "[1] <document id=test>\nHandbook.pdf p.1: The pilot launches on 18 March 2027." in prompt
    )


def test_answer_prompt_has_no_stop_note_without_a_stopped_answer():
    state = AgentState(project_id=uuid4(), user_message="What is the budget?")
    assert "stopped" not in synthesizer._build_user_prompt(state)
