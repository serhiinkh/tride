"""Tool calls of the larger OpenAI models, which take them only in the Responses API."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from openai.types.responses import ResponseFunctionToolCall, ResponseReasoningItem

from engine.providers.base import LlmMessage, ToolSpec, TurnNativeState, TurnToolCall
from engine.providers.openai_responses import OpenAIResponsesLLM

SEARCH = ToolSpec(name="search", description="Search.", parameters_schema={"type": "object"})
QUESTION = LlmMessage(role="user", content="Q")


def _provider(response, sent: list[dict]) -> OpenAIResponsesLLM:
    def create(**request):
        sent.append(request)
        return iter([SimpleNamespace(type=f"response.{response.status}", response=response)])

    provider = OpenAIResponsesLLM("a-key", "https://api.openai.com/v1", "big", reasoning="low")
    provider.__dict__["_client"] = SimpleNamespace(responses=SimpleNamespace(create=create))
    return provider


def _response(status: str = "completed", arguments: str = '{"query": "pilot"}'):
    output = [
        ResponseReasoningItem(id="rs_1", type="reasoning", summary=[], encrypted_content="sealed"),
        ResponseFunctionToolCall(
            type="function_call", call_id="call_1", name="search", arguments=arguments
        ),
    ]
    error = SimpleNamespace(code="server_error") if status == "failed" else None
    return SimpleNamespace(status=status, output=output, usage=None, error=error)


def test_the_next_round_returns_the_reasoning_and_openai_stores_nothing() -> None:
    sent: list[dict] = []
    provider = _provider(_response(), sent)
    events = list(
        provider.generate_with_tools_stream("system", [QUESTION], [SEARCH], tool_choice="required")
    )
    [call] = [event.call for event in events if isinstance(event, TurnToolCall)]
    [state] = [event.state for event in events if isinstance(event, TurnNativeState)]
    assert (call.id, call.arguments) == ("call_1", {"query": "pilot"})
    assert sent[0]["store"] is False and sent[0]["tool_choice"] == "required"
    assert sent[0]["reasoning"] == {"effort": "low"}

    own_turn = LlmMessage(role="assistant", content="", tool_calls=[call], provider_state=state)
    result = LlmMessage(role="tool", content="found", tool_call_id=call.id, tool_name="search")
    list(provider.generate_with_tools_stream("system", [QUESTION, own_turn, result], [SEARCH]))
    kinds = [item.get("type", item.get("role")) for item in sent[1]["input"]]
    assert kinds == ["user", "reasoning", "function_call", "function_call_output"]
    assert sent[1]["input"][1]["encrypted_content"] == "sealed"


def test_a_call_with_broken_arguments_still_gets_an_answer() -> None:
    events = _provider(_response(arguments="{"), []).generate_with_tools_stream(
        "system", [QUESTION], [SEARCH]
    )
    assert [event.call.arguments for event in events if isinstance(event, TurnToolCall)] == [{}]


def test_a_failed_answer_is_an_error() -> None:
    with pytest.raises(RuntimeError, match="server_error"):
        list(
            _provider(_response("failed"), []).generate_with_tools_stream(
                "system", [QUESTION], [SEARCH]
            )
        )
