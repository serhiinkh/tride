"""Continuation reuses saved primary passages rather than re-running retrieval."""

from engine.config import get_settings
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.agents.graph import planner, runner, synthesizer
from api.agents.graph.graph import _route_after_planner, build_graph
from api.agents.graph.state import AgentState, Evidence, Plan
from api.agents.types import InterruptedAnswer
from api.services.chat_service import _interrupted_answer
from engine.dto import CitationDTO
from engine.providers.base import LlmMessage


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


def classify(monkeypatch, state, intent):
    prompts = []

    def generate(system, prompt):
        prompts.append((system, prompt))
        return '{"intent":"' + intent + '", "budget_tool_calls":3}'

    monkeypatch.setattr(planner, "get_llm_provider", lambda: SimpleNamespace(generate=generate))
    return planner.planner_node(state), prompts


def test_planner_reuses_evidence_only_for_continuation_intent(monkeypatch, interrupted):
    state = AgentState(
        project_id=uuid4(), user_message="Continue please", interrupted_answer=interrupted
    )
    update, prompts = classify(monkeypatch, state, "continue_answer")
    state.plan = update["plan"]
    state.evidence = update["evidence"]
    assert _route_after_planner(state) == "synthesizer"
    assert state.evidence[0].citations == interrupted.citations
    assert "Recoverable interrupted-answer evidence is available" in prompts[0][1]
    assert interrupted.question in prompts[0][1]
    assert "without adding a new question or topic" in prompts[0][0]


def test_new_question_uses_normal_retrieval_even_after_stop(monkeypatch, interrupted):
    state = AgentState(
        project_id=uuid4(), user_message="What is the budget?", interrupted_answer=interrupted
    )
    update, _ = classify(monkeypatch, state, "follow_up")
    state.plan = update["plan"]
    assert "evidence" not in update
    assert _route_after_planner(state) == "searcher"


def test_unavailable_saved_evidence_cannot_skip_search(monkeypatch):
    state = AgentState(project_id=uuid4(), user_message="Continue please")
    update, _ = classify(monkeypatch, state, "continue_answer")
    state.plan = update["plan"]
    assert state.plan.intent == "follow_up"
    assert _route_after_planner(state) == "searcher"
    state.plan = Plan(intent="continue_answer")
    assert _route_after_planner(state) == "searcher"


def test_real_graph_continues_without_any_tool_actions_and_keeps_citations(
    monkeypatch, interrupted
):
    calls = []

    def generate(system, prompt):
        calls.append("plan")
        return '{"intent":"continue_answer", "budget_tool_calls":1}'

    def stream(system, prompt):
        calls.append("synthesize")
        assert interrupted.question in prompt
        assert "Do not restart the whole answer" in prompt
        assert "The pilot launches on 18 March 2027." in prompt
        assert "[The user stopped this response. It is incomplete.]" in prompt
        yield "The pilot launches on 18 March 2027 [1]. Pause after two incidents [2]."

    monkeypatch.setattr(planner, "get_llm_provider", lambda: SimpleNamespace(generate=generate))
    monkeypatch.setattr(synthesizer, "_use_direct_provider", lambda: True)
    monkeypatch.setattr(synthesizer, "get_llm_provider", lambda: SimpleNamespace(stream=stream))
    monkeypatch.setattr(runner, "COMPILED_GRAPH", build_graph())
    # The intent-routed continuation path exists only in the fixed engine.
    monkeypatch.setenv("CHAT_ENGINE", "fixed")
    get_settings.cache_clear()
    agent = runner.GraphChatAgent(
        project_id=uuid4(), session=object(), history_lines=[], interrupted_answer=interrupted
    )
    events = list(
        agent.run(
            [
                LlmMessage(role="user", content=interrupted.question),
                LlmMessage(
                    role="assistant",
                    content="[The user stopped this response. It is incomplete.]\n"
                    + interrupted.partial_answer,
                ),
            ],
            "Continue please",
        )
    )
    assert calls == ["plan", "synthesize"]
    assert not any(e.kind in {"tool_call", "tool_result", "error"} for e in events)
    assert events[-1].kind == "done"
    assert [c["chunk_id"] for c in events[-1].data["citations"]] == [
        str(c.chunk_id) for c in interrupted.citations
    ]
    assert events[-1].data["tool_events"] == []
    assert events[0].kind == "citations"


def test_continuation_prompt_does_not_duplicate_the_partial_answer(interrupted):
    state = AgentState(
        project_id=uuid4(),
        user_message="Continue please",
        interrupted_answer=interrupted,
        plan=Plan(intent="continue_answer"),
        evidence=[Evidence(source_node="continuation", citations=interrupted.citations)],
    )
    prompt = synthesizer._build_user_prompt(state)
    assert "interrupted answer is in the conversation history" in prompt
    assert "restat" in prompt and "not evidence" in prompt
