"""The loop chat engine: the model chooses its retrieval steps, while code
owns the budget, source numbering, tool scope and Stop."""

from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.agents.graph import orchestrator, runner, synthesizer
from api.agents.graph.graph import build_graph
from api.agents.graph.state import AgentState
from api.services.chat_service import _carried_citations
from engine.dto import CitationDTO
from engine.providers.base import (
    LlmMessage,
    ToolCall,
    TurnNativeState,
    TurnTextChunk,
    TurnToolCall,
)
from engine.providers.cancellation import GenerationCancelled, cancellation_scope


def _citation(text: str, chunk_id=None) -> CitationDTO:
    return CitationDTO(
        chunk_id=chunk_id or uuid4(),
        file_id=uuid4(),
        store_file_id=uuid4(),
        filename=f"{text}.pdf",
        page_no=1,
        content=f"{text} passage",
        score=0.5,
    )


class ScriptedLLM:
    """Plays back one list of tool calls per round and records each request."""

    def __init__(self, rounds: list[list[tuple[str, dict]]], *, text: str = "", native=None):
        self.rounds = rounds
        self.text = text
        self.native = native
        self.requests: list[dict] = []

    def generate_with_tools_stream(
        self, system, messages, tools, thinking=False, tool_choice="auto"
    ):
        self.requests.append(
            {
                "messages": list(messages),
                "tools": [t.name for t in tools],
                "tool_choice": tool_choice,
            }
        )
        index = len(self.requests) - 1
        if self.text:
            yield TurnTextChunk(text=self.text)
        calls = self.rounds[index] if index < len(self.rounds) else self.rounds[-1]
        for n, (name, args) in enumerate(calls):
            yield TurnToolCall(call=ToolCall(id=f"c{index}_{n}", name=name, arguments=args))
        if self.native is not None:
            yield TurnNativeState(state=self.native)


class FakeTools:
    """Stands in for the project-scoped tool runner, without a database."""

    def __init__(self, sources_by_query: dict[str, list[CitationDTO]] | None = None):
        self.sources_by_query = sources_by_query or {}
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, ctx, name, args, *, call_id, tool_events, writer):
        self.calls.append((name, args))
        if name == "search":
            sources = self.sources_by_query.get(args.get("query"), [])
            return {"query": args.get("query"), "results": [{} for _ in sources]}, sources
        if name == "list_files":
            return {"count": 1, "files": [{"id": "f1", "filename": "Plan.pdf"}]}, []
        return {"chunks": []}, []


def _state(**kwargs) -> AgentState:
    return AgentState(project_id=uuid4(), user_message=kwargs.pop("question", "Q?"), **kwargs)


def _run(monkeypatch, llm, tools=None, **state_kwargs):
    tools = tools or FakeTools()
    monkeypatch.setattr(orchestrator, "get_llm_provider", lambda: llm)
    monkeypatch.setattr(orchestrator, "run_tool_with_sources", tools)
    events: list[dict] = []
    update = orchestrator.orchestrator_node(
        _state(**state_kwargs), {"configurable": {"session": object()}}, events.append
    )
    return update, tools, events


def _sources(update) -> list[CitationDTO]:
    return [c for ev in update["evidence"] for c in ev.citations]


def test_greeting_finishes_without_retrieval(monkeypatch):
    llm = ScriptedLLM([[("answer", {})]])

    update, tools, _ = _run(monkeypatch, llm, question="Hi there")

    assert tools.calls == []
    assert len(llm.requests) == 1
    assert llm.requests[0]["tool_choice"] == "required"
    assert set(llm.requests[0]["tools"]) == {
        "search",
        "list_folders",
        "list_files",
        "get_file_chunks",
        "answer",
    }
    assert _sources(update) == []
    assert update["research_notes"] == ""


def test_follow_up_reuses_saved_sources_without_searching(monkeypatch):
    saved = [_citation("pilot"), _citation("risk")]
    llm = ScriptedLLM([[("answer", {"notes": "Use [2]."})]])

    update, tools, _ = _run(monkeypatch, llm, carried_citations=saved, question="More on 2?")

    assert tools.calls == []
    assert _sources(update) == saved
    prompt = llm.requests[0]["messages"][-1].content
    assert "[1] <document id=test>\npilot.pdf p.1: pilot passage" in prompt
    assert "[2] <document id=test>\nrisk.pdf p.1: risk passage" in prompt
    assert prompt.endswith("Question: More on 2?")
    assert update["research_notes"] == "Use [2]."


def test_new_sources_number_after_saved_ones_and_repeats_keep_their_number(monkeypatch):
    saved = _citation("saved")
    again = _citation("again", chunk_id=saved.chunk_id)
    fresh = _citation("fresh")
    tools = FakeTools({"first": [fresh], "second": [again, fresh]})
    llm = ScriptedLLM(
        [[("search", {"query": "first"})], [("search", {"query": "second"})], [("answer", {})]]
    )

    update, _, events = _run(monkeypatch, llm, tools, carried_citations=[saved])

    assert [c.chunk_id for c in _sources(update)] == [saved.chunk_id, fresh.chunk_id]
    second_result = json.loads(llm.requests[2]["messages"][-1].content)
    assert [p["source"] for p in second_result["passages"]] == [1, 2]
    snapshots = [e["citations"] for e in events if e["event"] == "citations"]
    assert [len(s) for s in snapshots] == [2, 2]


def test_model_sees_tool_results_paired_with_its_calls(monkeypatch):
    tools = FakeTools({"pilot": [_citation("pilot")]})
    llm = ScriptedLLM(
        [[("search", {"query": "pilot"}), ("list_files", {})], [("answer", {})]],
        native="opaque-native-turn",
    )

    update, _, _ = _run(monkeypatch, llm, tools)

    second = llm.requests[1]["messages"]
    assistant, search_result, list_result = second[-3:]
    assert assistant.role == "assistant"
    assert [c.name for c in assistant.tool_calls] == ["search", "list_files"]
    assert assistant.provider_state == "opaque-native-turn"
    assert (search_result.tool_call_id, list_result.tool_call_id) == ("c0_0", "c0_1")
    # File lists become navigation context for the answer, never sources.
    walker = [ev for ev in update["evidence"] if ev.source_node == "navigation"]
    assert walker[0].raw_chunks[0]["files"]["count"] == 1


def test_tool_budget_ends_research_and_tells_the_answer_step(monkeypatch):
    llm = ScriptedLLM([[("search", {"query": "x"}), ("search", {"query": "y"})]])

    update, tools, _ = _run(monkeypatch, llm)

    assert len(tools.calls) == orchestrator.MAX_TOOL_CALLS
    assert len(llm.requests) == orchestrator.MAX_TOOL_CALLS // 2
    assert "tool call limit" in update["research_notes"]


def test_round_budget_ends_research(monkeypatch):
    monkeypatch.setattr(orchestrator, "MAX_TOOL_CALLS", 100)
    llm = ScriptedLLM([[("list_folders", {})]])

    update, tools, _ = _run(monkeypatch, llm)

    assert len(llm.requests) == orchestrator.MAX_ROUNDS
    assert "round limit" in update["research_notes"]


def test_deadline_ends_research(monkeypatch):
    clock = iter([0.0, 0.0, 0.0, 100.0, 100.0, 100.0])
    monkeypatch.setattr(orchestrator.time, "monotonic", lambda: next(clock))
    llm = ScriptedLLM([[("list_folders", {})]])

    update, tools, _ = _run(monkeypatch, llm)

    assert len(tools.calls) == 1
    assert "time limit" in update["research_notes"]


def test_unknown_tool_is_refused_without_running_anything(monkeypatch):
    llm = ScriptedLLM([[("delete_file", {"file_id": "x"})], [("answer", {})]])

    update, tools, _ = _run(monkeypatch, llm)

    assert tools.calls == []
    assert json.loads(llm.requests[1]["messages"][-1].content) == {
        "error": "unknown tool: delete_file"
    }
    assert update["tool_events"][0].summary == "error: unknown tool: delete_file"


def test_round_text_is_discarded(monkeypatch):
    llm = ScriptedLLM([[("answer", {})]], text="Draft answer the user must not see.")

    update, _, events = _run(monkeypatch, llm)

    assert not any(e["event"] == "text_chunk" for e in events)
    assert "Draft answer" not in update["research_notes"]


def test_text_after_a_search_ends_research(monkeypatch):
    """Ollama does not enforce the `answer` call."""
    llm = ScriptedLLM([[("search", {"query": "release"})], []], text="I can answer now.")

    update, tools, events = _run(monkeypatch, llm)

    assert len(llm.requests) == 2 and len(tools.calls) == 1
    assert "I can answer now." not in update["research_notes"]
    assert not any(e["event"] == "text_chunk" for e in events)


def test_model_that_ignores_tools_fails_clearly(monkeypatch):
    llm = ScriptedLLM([[]], text="I can answer now.")

    with pytest.raises(orchestrator.ResearchModelError, match="tool calling"):
        _run(monkeypatch, llm)

    assert len(llm.requests) == 1


def test_stop_between_rounds_starts_no_further_round(monkeypatch):
    stopped = {"value": False}
    tools = FakeTools()

    def stop_after_first_tool(*args, **kwargs):
        stopped["value"] = True
        return tools(*args, **kwargs)

    llm = ScriptedLLM([[("list_folders", {})], [("answer", {})]])
    with cancellation_scope(lambda: stopped["value"]), pytest.raises(GenerationCancelled):
        _run(monkeypatch, llm, stop_after_first_tool)

    assert len(llm.requests) == 1


def test_loop_graph_streams_only_the_answer_with_one_citation_order(monkeypatch):
    saved = _citation("saved")
    fresh = _citation("fresh")
    llm = ScriptedLLM(
        [[("search", {"query": "q"})], [("answer", {"notes": "Compare both."})]], text="hidden"
    )
    tools = FakeTools({"q": [fresh]})
    prompts: list[str] = []

    def stream(system, prompt):
        prompts.append(prompt)
        yield "Saved [1] and fresh [2]. Phantom [3]."

    monkeypatch.setattr(orchestrator, "get_llm_provider", lambda: llm)
    monkeypatch.setattr(orchestrator, "run_tool_with_sources", tools)
    monkeypatch.setattr(synthesizer, "_use_direct_provider", lambda: True)
    monkeypatch.setattr(synthesizer, "get_llm_provider", lambda: SimpleNamespace(stream=stream))
    monkeypatch.setattr(runner, "COMPILED_GRAPH", build_graph())
    agent = runner.GraphChatAgent(
        project_id=uuid4(), session=object(), history_lines=[], carried_citations=[saved]
    )

    events = list(agent.run([], "Compare"))

    text = "".join(e.data["text"] for e in events if e.kind == "text_chunk")
    assert text == "Saved [1] and fresh [2]. Phantom [3]."
    assert "hidden" not in text
    assert "[1] <document id=test>\nsaved.pdf p.1: saved passage" in prompts[0]
    assert "[2] <document id=test>\nfresh.pdf p.1: fresh passage" in prompts[0]
    assert "Research notes (guidance, not evidence): Compare both." in prompts[0]
    done = events[-1]
    assert done.kind == "done"
    assert done.data["full_text"] == "Saved [1] and fresh [2]. Phantom."
    assert [c["chunk_id"] for c in done.data["citations"]] == [
        str(saved.chunk_id),
        str(fresh.chunk_id),
    ]


def _message(role: str, citations: list[CitationDTO] | None = None):
    return SimpleNamespace(
        role=role,
        citations=[c.model_dump(mode="json") for c in citations] if citations else None,
    )


def test_carried_sources_keep_the_latest_answers_numbering():
    a, b, c = _citation("a"), _citation("b"), _citation("c")
    prior = [
        _message("user"),
        _message("assistant", [a, b]),
        _message("user"),
        _message("assistant", [c, a, c]),
    ]

    carried = _carried_citations(prior)

    # Latest answer verbatim (duplicates keep positions), then only new
    # passages from the answer before it.
    assert [x.chunk_id for x in carried] == [c.chunk_id, a.chunk_id, c.chunk_id, b.chunk_id]


def test_carried_sources_use_only_the_last_two_answers_and_stop_at_the_cap(monkeypatch):
    old, mid, new = _citation("old"), _citation("mid"), _citation("new")
    prior = [
        _message("assistant", [old]),
        _message("assistant", [mid]),
        _message("assistant", [new]),
    ]

    assert [x.chunk_id for x in _carried_citations(prior)] == [new.chunk_id, mid.chunk_id]

    big = [_citation("x" * 5_000) for _ in range(4)]
    assert len(_carried_citations([_message("assistant", big)])) == 2


def test_history_without_saved_sources_carries_nothing():
    assert _carried_citations([_message("user"), _message("assistant")]) == []


def test_loop_rounds_skip_empty_history_entries():
    state = _state(
        prior_messages=[{"role": "user", "content": "Hi"}, {"role": "assistant", "content": ""}]
    )
    messages = orchestrator._initial_messages(state, orchestrator._Registry([]))
    assert [m.role for m in messages] == ["user", "user"]
    assert isinstance(messages[0], LlmMessage)


def test_loop_searches_skip_the_query_rewrite(monkeypatch):
    seen = []
    tools = FakeTools()

    def record(ctx, *args, **kwargs):
        seen.append(ctx.rewrite_queries)
        return tools(ctx, *args, **kwargs)

    llm = ScriptedLLM([[("search", {"query": "pilot budget"})], [("answer", {})]])
    _run(monkeypatch, llm, record)

    assert seen == [False]


@pytest.mark.parametrize("rewrite, expected_queries", [(True, ["q", "q variant"]), (False, ["q"])])
def test_smart_search_rewrites_only_when_asked(rewrite, expected_queries):
    from api.services.search_service import SearchService

    service = SearchService.__new__(SearchService)
    rewrites = []
    searched = []
    service._rewrite_queries = lambda query, history: rewrites.append(query) or [query, "q variant"]
    service._resolve_store = lambda project_id, store_id: None
    service._search_pool = lambda **kwargs: searched.append(kwargs["query"]) or []

    service.smart_search(project_id=uuid4(), user_query="q", rewrite=rewrite)

    assert searched == expected_queries
    assert rewrites == (["q"] if rewrite else [])


def _tool_payloads(llm: ScriptedLLM) -> list[dict]:
    return [json.loads(m.content) for m in llm.requests[-1]["messages"] if m.role == "tool"]


def test_passage_found_again_points_to_the_earlier_text(monkeypatch):
    a, b, c = _citation("a"), _citation("b"), _citation("c")
    llm = ScriptedLLM(
        [
            [("search", {"query": "one"})],
            [("search", {"query": "two"})],
            [("search", {"query": "one"})],
            [("answer", {})],
        ]
    )

    update, _, _ = _run(monkeypatch, llm, FakeTools({"one": [a, b], "two": [b, c]}))

    first, second, third = _tool_payloads(llm)
    assert [p["content"] for p in first["passages"]] == ["a passage", "b passage"]
    assert second["passages"][0] == {"source": 2, "filename": "b.pdf", "already_shown": True}
    assert second["passages"][1]["content"] == "c passage"
    assert third["note"].startswith("Nothing new")
    # The answer step still gets every source, once and in full.
    assert [s.content for s in _sources(update)] == ["a passage", "b passage", "c passage"]


def test_saved_source_preview_does_not_count_as_shown(monkeypatch):
    saved = _citation("saved")
    llm = ScriptedLLM([[("search", {"query": "q"})], [("answer", {})]])

    _run(monkeypatch, llm, FakeTools({"q": [saved]}), carried_citations=[saved])

    assert _tool_payloads(llm)[0]["passages"][0]["content"] == "saved passage"


def test_passage_cut_off_by_the_size_limit_is_sent_again(monkeypatch):
    a, b = _citation("a"), _citation("b")
    monkeypatch.setattr(orchestrator, "MAX_TOOL_RESULT_CHARS", 250)
    shown: set[int] = set()

    orchestrator._render_for_model("search", {"query": "q"}, [a, b], [1, 2], shown)

    assert shown == {1}


def test_rounds_only_add_messages_so_the_model_cache_keeps_working(monkeypatch):
    a, b = _citation("a"), _citation("b")
    llm = ScriptedLLM(
        [[("search", {"query": "one"})], [("search", {"query": "two"})], [("answer", {})]]
    )

    _run(monkeypatch, llm, FakeTools({"one": [a], "two": [a, b]}))

    for earlier, later in zip(llm.requests, llm.requests[1:], strict=False):
        assert later["messages"][: len(earlier["messages"])] == earlier["messages"]
