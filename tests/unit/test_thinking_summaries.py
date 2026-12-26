"""Public Gemini summaries remain separate from answers and opaque signatures."""

from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
import langchain_google_genai
from langchain_core.messages import AIMessageChunk

from api.agents.graph import chat_model, runner, synthesizer
from api.agents.graph.state import AgentState
from api.agents.graph.stream_content import answer_text, gemini_summary
from engine.dto import ToolEventDTO
from engine.providers.base import TurnTextChunk, TurnThought


def mixed_chunk():
    return AIMessageChunk(
        content=[
            {
                "type": "thinking",
                "thinking": "Checking the evidence. ",
                "signature": "OPAQUE_SECRET",
            },
            {"type": "text", "text": "The answer.", "extras": {"signature": "OPAQUE_SECRET"}},
        ]
    )


def test_explicit_summary_blocks_never_leak_into_answer_or_copy_signatures():
    chunk = mixed_chunk()
    assert answer_text(chunk) == "The answer."
    assert gemini_summary(chunk) == "Checking the evidence. "
    assert gemini_summary(AIMessageChunk(content="Just answer text")) == ""
    assert answer_text(object()) == gemini_summary(object()) == ""
    assert (
        gemini_summary(
            AIMessageChunk(content=[{"type": "reasoning", "reasoning": "Other provider"}])
        )
        == ""
    )


@pytest.mark.parametrize(
    "thinking,gateway,expected",
    [(True, "", True), (False, "", False), (True, "https://gateway.example.com", False)],
)
def test_langchain_stream_gates_summary_and_records_usage_once(
    monkeypatch, thinking, gateway, expected
):
    state = AgentState(project_id=uuid4(), user_message="Question", thinking=thinking)
    settings = SimpleNamespace(
        llm_gateway=gateway,
        llm_provider="gemini",
        gemini_llm_model="gemini-model",
        llm_gateway_chat_model="alias",
        llm_gateway_adapter="openai_compat",
    )
    seen_usage = []
    usage_calls = []

    def model_call(**kwargs):
        usage_calls.append(kwargs)
        return nullcontext(SimpleNamespace(langchain=seen_usage.append))

    monkeypatch.setattr(synthesizer, "model_call", model_call)
    monkeypatch.setattr(synthesizer, "get_settings", lambda: settings)
    monkeypatch.setattr(synthesizer, "_use_direct_provider", lambda: False)
    chunks = [mixed_chunk(), AIMessageChunk(content=" More.")]
    monkeypatch.setattr(
        synthesizer,
        "get_synthesizer_chat_model",
        lambda **kw: SimpleNamespace(stream=lambda messages: iter(chunks)),
    )
    events = []
    result = synthesizer.synthesizer_node(state, events.append)
    assert result["answer_text"] == "The answer. More."
    assert len(usage_calls) == 1 and len(seen_usage) == 2
    thoughts = [event for event in events if event["event"] == "thought"]
    assert bool(thoughts) == expected
    assert bool(result["tool_events"]) == expected
    if expected:
        saved = result["tool_events"][0]
        assert saved.summary == "".join(event["text"] for event in thoughts)
        assert saved.id == thoughts[0]["id"]
        assert "OPAQUE_SECRET" not in saved.model_dump_json()


def test_summary_is_bounded_identically_live_and_saved():
    events = []
    stream = synthesizer._SummaryStream(events.append)
    stream.append("a" * 23_999)
    stream.append("bc")
    stream.append("discarded")
    assert len(stream.events()[0].summary) == 24_000
    assert stream.events()[0].summary == "".join(event["text"] for event in events)
    assert synthesizer._SummaryStream(events.append).events() == []


def test_vertex_uses_existing_event_stream_without_an_extra_request(monkeypatch):
    calls = []

    def stream(system, messages, tools, thinking):
        calls.append((messages, tools, thinking))
        yield TurnThought(text="Compare the passages.")
        yield TurnTextChunk(text="Answer.")

    monkeypatch.setattr(
        synthesizer, "get_llm_provider", lambda: SimpleNamespace(generate_with_tools_stream=stream)
    )
    events = []
    result = synthesizer._direct_provider_synthesizer_node(
        AgentState(project_id=uuid4(), user_message="Question", thinking=True), events.append
    )
    assert len(calls) == 1 and calls[0][1:] == ([], True)
    assert [event["event"] for event in events] == ["thought", "text_chunk"]
    assert result["answer_text"] == "Answer."
    assert result["tool_events"][0].summary == "Compare the passages."


@pytest.mark.parametrize("final_snapshot", [False, True])
def test_runner_stream_and_replay_keep_summary_separate_and_actions_intact(
    monkeypatch, final_snapshot
):
    action = ToolEventDTO(id="search", name="search", summary="No results")
    summary = ToolEventDTO(id="thought", name="thought", summary="Checking. Done.")
    frames = [
        ("custom", {"event": "tool_call", "id": action.id, "name": action.name}),
        ("custom", {"event": "tool_result", "id": action.id, "summary": action.summary}),
        ("custom", {"event": "thought", "id": "thought", "text": "Checking. "}),
        ("custom", {"event": "thought", "id": "thought", "text": "Done."}),
        ("messages", (mixed_chunk(), {"langgraph_node": "synthesizer"})),
    ]
    if final_snapshot:
        frames.append(("values", {"answer_text": "The answer.", "tool_events": [action, summary]}))
    monkeypatch.setattr(
        runner, "COMPILED_GRAPH", SimpleNamespace(stream=lambda *args, **kw: iter(frames))
    )
    events = list(
        runner.GraphChatAgent(
            project_id=uuid4(), session=object(), history_lines=[], thinking=True
        ).run([], "Question")
    )
    assert events[-1].data["full_text"] == "The answer."
    assert [event.data["text"] for event in events if event.kind == "text_chunk"] == ["The answer."]
    stored = events[-1].data["tool_events"]
    assert [item["name"] for item in stored] == ["search", "thought"]
    assert stored[-1]["summary"] == summary.summary
    assert "OPAQUE_SECRET" not in str(events)
    assert [
        item.content
        for item in synthesizer._history_messages(
            AgentState(
                project_id=uuid4(),
                user_message="Follow up",
                prior_messages=[{"role": "assistant", "content": events[-1].data["full_text"]}],
            )
        )
    ] == ["The answer."]


def test_only_thinking_requests_enable_provider_summaries(monkeypatch):
    monkeypatch.setattr(
        chat_model,
        "get_settings",
        lambda: SimpleNamespace(gemini_llm_model="gemini-4-hydrogen", chat_thinking_level="low"),
    )
    monkeypatch.setattr(chat_model, "resolve_gemini_auth", lambda: ("api_key", "dummy"))
    monkeypatch.setattr(langchain_google_genai, "ChatGoogleGenerativeAI", lambda **kw: kw)
    assert chat_model._gemini(thinking=True)["include_thoughts"] is True
    assert "thinking_level" not in chat_model._gemini(thinking=True)
    assert "include_thoughts" not in chat_model._gemini(thinking=False)
    assert chat_model._gemini(thinking=False)["thinking_level"] == "low"
