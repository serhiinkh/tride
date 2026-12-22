"""Stopping is durable control flow, distinct from a disconnect or provider error."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from google.genai import types
import api.services.chat_cancellation as cancellation_module
from langgraph.graph import END, START, StateGraph

from api.agents.graph import runner, synthesizer
from api.agents.graph.state import AgentState
from api.agents.types import AgentEvent
from api.services.chat_cancellation import ChatCancellation
from api.services.chat_service import (
    ChatNotFoundError,
    _history_content,
    _to_llm_messages,
    _format_history_lines,
)
from engine.providers.base import TurnTextChunk, TurnThought
from engine.providers.cancellation import (
    GenerationCancelled,
    cancellation_scope,
    cancellable_stream,
    check_cancelled,
)
from engine.providers import gemini, usage
from tests.unit.test_chat_retry import chat_service  # noqa: F401 -- shared persistence fixture


def test_cancellation_scope_is_reset_and_bypasses_exception_fallbacks():
    with cancellation_scope(lambda: True):
        with pytest.raises(GenerationCancelled):
            try:
                check_cancelled()
            except Exception:
                pytest.fail("Stop must bypass provider retries and planner fallbacks")
    check_cancelled()


def test_cancelled_stream_closes_without_consuming_more_chunks():
    closed = []
    consumed = []
    stopped = False

    def source():
        try:
            for i in range(10):
                consumed.append(i)
                yield i
        finally:
            closed.append(True)

    with cancellation_scope(lambda: stopped):
        stream = cancellable_stream(source())
        assert next(stream) == 0
        stopped = True
        with pytest.raises(GenerationCancelled):
            next(stream)
    assert consumed == [0] and closed == [True]


def test_actual_langgraph_unwinds_native_synthesis_and_keeps_partial_text(monkeypatch):
    stop = {"requested": False, "closed": False}

    def source(*args, **kwargs):
        try:
            yield TurnThought(text="Examining sources.")
            yield TurnTextChunk(text="Partial answer")
            stop["requested"] = True
            yield TurnTextChunk(text=" must not appear")
        finally:
            stop["closed"] = True

    monkeypatch.setattr(synthesizer, "_use_direct_provider", lambda: True)
    monkeypatch.setattr(
        synthesizer, "get_llm_provider", lambda: SimpleNamespace(generate_with_tools_stream=source)
    )
    graph = StateGraph(AgentState)
    graph.add_node("synthesizer", synthesizer.synthesizer_node)
    graph.add_edge(START, "synthesizer")
    graph.add_edge("synthesizer", END)
    monkeypatch.setattr(runner, "COMPILED_GRAPH", graph.compile())
    with cancellation_scope(lambda: stop["requested"]):
        events = list(
            runner.GraphChatAgent(
                project_id=uuid4(), session=object(), history_lines=[], thinking=True
            ).run([], "Question")
        )
    assert stop["closed"]
    assert not any(event.kind == "error" for event in events)
    done = events[-1]
    assert done.kind == "done" and done.data["stopped"]
    assert done.data["full_text"] == "Partial answer"
    assert done.data["tool_events"][0]["summary"] == "Examining sources."


def test_stop_before_graph_starts_performs_no_work(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("A stopped request must not launch the graph")

    monkeypatch.setattr(runner, "COMPILED_GRAPH", SimpleNamespace(stream=forbidden))
    with cancellation_scope(lambda: True):
        events = list(
            runner.GraphChatAgent(project_id=uuid4(), session=object(), history_lines=[]).run(
                [], "Question"
            )
        )
    assert len(events) == 1
    assert events[0].data["stopped"] and events[0].data["full_text"] == ""


def test_stopped_pair_persists_and_replays_without_regeneration(chat_service, monkeypatch):  # noqa: F811 -- injected shared fixture
    service, state, args = chat_service
    calls = []

    def run(*unused):
        calls.append(True)
        yield AgentEvent(
            "done", {"full_text": "Partial", "citations": [], "tool_events": [], "stopped": True}
        )

    monkeypatch.setattr(runner.GraphChatAgent, "run", run)
    first = list(service.send_message_stream(**args))
    assert first[-1].event == "assistant"
    assert first[-1].data["status"] == "stopped"
    assert first[-1].data["content"] == "Partial"
    assert list(service.send_message_stream(**args)) == first
    assert len(state["committed"]) == 2 and calls == [True]


def test_stop_checks_chat_ownership_before_writing(chat_service, monkeypatch):  # noqa: F811 -- injected shared fixture
    service, state, args = chat_service
    with pytest.raises(ChatNotFoundError):
        service.stop(
            project_id=uuid4(),
            chat_id=args["chat_id"],
            requester_user_id=args["requester_user_id"],
            request_id=args["request_id"],
        )
    assert not state["locked"] and not state["committed"]


def test_stop_probe_observes_other_sessions_and_latches(monkeypatch):
    module = cancellation_module
    queries = []
    requested = [False]

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    class Repo:
        def __init__(self, session):
            pass

        def requested(self, chat_id, request_id):
            queries.append((chat_id, request_id))
            return requested[0]

    monkeypatch.setattr(module, "get_sessionmaker", lambda: Session)
    monkeypatch.setattr(module, "ChatStopRepository", Repo)
    clock = [0.0]
    monkeypatch.setattr(module, "monotonic", lambda: clock[0])
    probe = ChatCancellation(uuid4(), uuid4())
    assert not probe()
    requested[0] = True
    assert not probe()  # throttled
    clock[0] = 0.3
    assert probe()
    requested[0] = False
    assert probe()  # once stopped, no more reads
    assert len(queries) == 2


def test_gemini_sdk_stream_is_closed_when_consumption_stops(monkeypatch):
    closed = []

    class Response:
        def __iter__(self):
            return self

        def __next__(self):
            return SimpleNamespace(text="chunk", usage_metadata=None)

        def close(self):
            closed.append(True)

    provider = gemini.GeminiLLM(api_key="dummy", model="gemini-model")
    monkeypatch.setattr(
        gemini,
        "_build_client",
        lambda **kwargs: SimpleNamespace(
            models=SimpleNamespace(generate_content_stream=lambda **kw: Response())
        ),
    )
    stream = provider.stream("System", "Question")
    assert next(stream) == "chunk"
    stream.close()
    assert closed == [True]


def test_langchain_gemini_stream_closes_its_native_response(monkeypatch):

    closed = []

    def response(**kwargs):
        try:
            yield types.GenerateContentResponse(
                candidates=[
                    types.Candidate(content=types.Content(parts=[types.Part(text="chunk")]))
                ]
            )
            yield types.GenerateContentResponse(
                candidates=[types.Candidate(content=types.Content(parts=[types.Part(text="more")]))]
            )
        finally:
            closed.append(True)

    model = ChatGoogleGenerativeAI(model="gemini-4-hydrogen", google_api_key="dummy", max_retries=0)
    monkeypatch.setattr(model.client.models, "generate_content_stream", response)
    stream = cancellable_stream(model.stream("Question"))
    assert next(stream).text == "chunk"
    stream.close()
    assert closed == [True]


@pytest.mark.parametrize("field", ["project_id", "requester_user_id"])
def test_stop_rejects_other_projects_and_owners(chat_service, field):  # noqa: F811 -- injected shared fixture
    service, state, args = chat_service
    stop_args = {
        key: args[key] for key in ("project_id", "chat_id", "requester_user_id", "request_id")
    }
    stop_args[field] = uuid4()
    with pytest.raises(ChatNotFoundError):
        service.stop(**stop_args)
    assert state["committed"] == []


def test_stopped_history_is_explicitly_incomplete():
    partial = SimpleNamespace(role="assistant", status="stopped", content="A partial sentence")
    assert (
        _history_content(partial)
        == "[The user stopped this response. It is incomplete.]\nA partial sentence"
    )
    assert _to_llm_messages([partial])[0].content == _history_content(partial)
    assert "incomplete" in _format_history_lines([partial])[0]
    partial.status = "completed"
    assert _history_content(partial) == "A partial sentence"


def test_model_call_does_not_start_or_retry_after_stop(monkeypatch):
    recorded = []
    monkeypatch.setattr(usage, "persist_usage", recorded.append)
    with cancellation_scope(lambda: True), pytest.raises(GenerationCancelled):
        with usage.model_call(provider="gemini", model="model"):
            pytest.fail("No provider request may start")
    assert recorded == []
    stop = [False]
    with cancellation_scope(lambda: stop[0]), pytest.raises(GenerationCancelled):
        with usage.model_call(provider="gemini", model="model"):
            stop[0] = True  # stop received during a blocking provider call
    assert len(recorded) == 1 and recorded[0]["status"] == "cancelled"


def test_openai_compatible_langchain_stream_closes_only_its_response(monkeypatch):
    closed = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            closed.append(True)

        def __iter__(self):
            return self

        def __next__(self):
            return {
                "id": "call",
                "model": "alias",
                "choices": [{"index": 0, "delta": {"content": "partial"}, "finish_reason": None}],
            }

    model = ChatOpenAI(
        model="alias", api_key="dummy", base_url="https://gateway.example.com/v1", stream_usage=True
    )
    monkeypatch.setattr(model.client, "create", lambda **kwargs: Response())
    stream = cancellable_stream(model.stream("Question"))
    assert next(stream).text == "partial"
    stream.close()
    assert closed == [True]
