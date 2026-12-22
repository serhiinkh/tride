"""Provider contracts a multi-round tool loop depends on: Gemini gets its
own turn back with thought signatures, invented call IDs never reach
Google, parallel results go back together, and both adapters can require
a tool call."""

from __future__ import annotations

from types import SimpleNamespace

from google.genai import types

import engine.providers.gemini as gemini
from engine.providers.base import LlmMessage, ToolCall, ToolSpec, TurnNativeState, TurnToolCall
from engine.providers.openai_compat import OpenAICompatLLM

SEARCH = ToolSpec(name="search", description="Search.", parameters_schema={"type": "object"})


def _gemini_with_stream(chunks, captured):
    def generate_content_stream(**kwargs):
        captured.append(kwargs)
        return iter(chunks)

    provider = gemini.GeminiLLM(api_key="k", model="gemini-test")
    provider.__dict__["_client"] = SimpleNamespace(
        models=SimpleNamespace(generate_content_stream=generate_content_stream)
    )
    return provider


def _chunk(*parts):
    return SimpleNamespace(
        usage_metadata=None,
        candidates=[SimpleNamespace(content=types.Content(role="model", parts=list(parts)))],
    )


def test_gemini_round_returns_its_native_turn_with_signatures():
    signed_call = types.Part(
        function_call=types.FunctionCall(name="search", args={"query": "pilot"}),
        thought_signature=b"opaque-signature",
    )
    captured: list[dict] = []
    provider = _gemini_with_stream([_chunk(types.Part(text="")), _chunk(signed_call)], captured)

    events = list(
        provider.generate_with_tools_stream(
            "system",
            [LlmMessage(role="user", content="Q")],
            [SEARCH],
            tool_choice="required",
        )
    )

    call = next(e for e in events if isinstance(e, TurnToolCall)).call
    native = next(e for e in events if isinstance(e, TurnNativeState)).state
    assert call.id.startswith("tride_call_")
    assert native.parts[-1].thought_signature == b"opaque-signature"
    mode = captured[0]["config"].tool_config.function_calling_config.mode
    assert mode == types.FunctionCallingConfigMode.ANY


def test_gemini_answer_round_does_not_force_tools():
    captured: list[dict] = []
    provider = _gemini_with_stream([_chunk(types.Part(text="Hello"))], captured)

    events = list(
        provider.generate_with_tools_stream("s", [LlmMessage(role="user", content="Q")], [])
    )

    assert captured[0]["config"].tool_config is None
    assert not any(isinstance(e, TurnNativeState) for e in events)


def test_gemini_replays_native_turn_and_never_sends_invented_ids():
    native = types.Content(
        role="model",
        parts=[
            types.Part(
                function_call=types.FunctionCall(name="search", args={}),
                thought_signature=b"sig",
            ),
            types.Part(function_call=types.FunctionCall(id="g-1", name="list_files", args={})),
        ],
    )
    messages = [
        LlmMessage(role="user", content="Q"),
        LlmMessage(
            role="assistant",
            content="",
            tool_calls=[
                ToolCall(id="tride_call_1234abcd", name="search", arguments={}),
                ToolCall(id="g-1", name="list_files", arguments={}),
            ],
            provider_state=native,
        ),
        LlmMessage(
            role="tool", content="r1", tool_call_id="tride_call_1234abcd", tool_name="search"
        ),
        LlmMessage(role="tool", content="r2", tool_call_id="g-1", tool_name="list_files"),
    ]

    contents = gemini._to_gemini_contents(messages)

    assert [c.role for c in contents] == ["user", "model", "user"]
    assert contents[1] is native
    responses = [part.function_response for part in contents[2].parts]
    assert [(r.id, r.name) for r in responses] == [(None, "search"), ("g-1", "list_files")]


def test_gemini_rebuilt_turn_drops_invented_ids():
    content = gemini._to_gemini_content(
        LlmMessage(
            role="assistant",
            content="",
            tool_calls=[ToolCall(id="tride_call_1234abcd", name="search", arguments={"q": 1})],
        )
    )
    assert content.parts[0].function_call.id is None


def test_openai_compat_requires_tool_call_when_asked():
    captured: list[dict] = []

    def create(**kwargs):
        captured.append(kwargs)
        return iter([])

    provider = OpenAICompatLLM(base_url="http://localhost:1/v1", api_key="k", model="m")
    provider.__dict__["_client"] = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )

    list(
        provider.generate_with_tools_stream(
            "s", [LlmMessage(role="user", content="Q")], [SEARCH], tool_choice="required"
        )
    )
    list(provider.generate_with_tools_stream("s", [LlmMessage(role="user", content="Q")], [SEARCH]))

    assert captured[0]["tool_choice"] == "required"
    assert "tool_choice" not in captured[1]
