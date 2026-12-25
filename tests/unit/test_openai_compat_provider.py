"""Unit-ish tests for the OpenAI-compatible provider's pure helpers.

The tricky bits (streamed tool-call accumulation, message translation,
dim mismatch warning) are isolated as module-level functions so they
can be tested without spinning up an OpenAI-compatible server. The
full HTTP path is exercised manually against Ollama (see README
"Switching models") and is not part of `make smoke`.
"""

from __future__ import annotations

import json
import logging

from engine.embedding_sizes import KNOWN_EMBEDDING_DIMS
from engine.providers.base import LlmMessage, ToolCall, ToolSpec
from engine.providers.openai_compat import (
    OpenAICompatEmbedding,
    OpenAICompatLLM,
    _accumulate_tool_call,
    _build_openai_client,
    _finalize_tool_calls,
    _to_openai_messages,
    _tool_specs_to_openai,
    _warn_if_dim_mismatch,
)


# --- Fakes mirroring the OpenAI SDK shapes consumed by helpers ---


class _FakeFunction:
    def __init__(self, name: str = "", arguments: str = "") -> None:
        self.name = name
        self.arguments = arguments


class _FakeToolCallDelta:
    """Mirrors `openai.types.chat.chat_completion_chunk.ChoiceDeltaToolCall`."""

    def __init__(self, index: int, id_: str = "", fn: _FakeFunction | None = None) -> None:
        self.index = index
        self.id = id_
        self.function = fn


class _FakeFinishedToolCall:
    """Mirrors the buffered (non-streamed) `tool_calls[*]` shape."""

    def __init__(self, id_: str, name: str, arguments: str) -> None:
        self.id = id_
        self.function = _FakeFunction(name=name, arguments=arguments)


# --- _to_openai_messages ---


def test_to_openai_messages_user_role() -> None:
    out = _to_openai_messages([LlmMessage(role="user", content="hi")])
    assert out == [{"role": "user", "content": "hi"}]


def test_to_openai_messages_assistant_with_tool_calls() -> None:
    msg = LlmMessage(
        role="assistant",
        content="checking…",
        tool_calls=[
            ToolCall(id="c1", name="search", arguments={"query": "auth flow"}),
        ],
    )
    [out] = _to_openai_messages([msg])
    assert out["role"] == "assistant"
    assert out["content"] == "checking…"
    assert out["tool_calls"] == [
        {
            "id": "c1",
            "type": "function",
            "function": {
                "name": "search",
                "arguments": json.dumps({"query": "auth flow"}),
            },
        }
    ]


def test_to_openai_messages_tool_role_carries_call_id() -> None:
    msg = LlmMessage(
        role="tool",
        content='{"results": []}',
        tool_call_id="c1",
        tool_name="search",
    )
    out = _to_openai_messages([msg])
    assert out == [
        {
            "role": "tool",
            "tool_call_id": "c1",
            "content": '{"results": []}',
        }
    ]


# --- _tool_specs_to_openai ---


def test_tool_specs_to_openai_wraps_each_in_function_envelope() -> None:
    specs = [
        ToolSpec(
            name="search",
            description="Search the KB",
            parameters_schema={"type": "object", "properties": {"query": {"type": "string"}}},
        ),
        ToolSpec(
            name="list_folders",
            description="List folders",
            parameters_schema={"type": "object", "properties": {}},
        ),
    ]
    out = _tool_specs_to_openai(specs)
    assert len(out) == 2
    assert out[0] == {
        "type": "function",
        "function": {
            "name": "search",
            "description": "Search the KB",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
        },
    }
    assert out[1]["function"]["name"] == "list_folders"


# --- streamed tool-call accumulator ---


def test_accumulator_stitches_args_split_across_chunks() -> None:
    """Real OpenAI streams a single tool call across many deltas, with
    `function.arguments` arriving as string fragments. The accumulator
    must concatenate them and emit one ToolCall with the joined JSON."""
    buf: dict[int, dict[str, str]] = {}
    _accumulate_tool_call(
        _FakeToolCallDelta(0, "call_xyz", _FakeFunction(name="search", arguments='{"que')),
        buf,
    )
    _accumulate_tool_call(
        _FakeToolCallDelta(0, "", _FakeFunction(arguments='ry": "all ')),
        buf,
    )
    _accumulate_tool_call(
        _FakeToolCallDelta(0, "", _FakeFunction(arguments='data"}')),
        buf,
    )
    calls = list(_finalize_tool_calls(buf))
    assert len(calls) == 1
    assert calls[0].id == "call_xyz"
    assert calls[0].name == "search"
    assert calls[0].arguments == {"query": "all data"}


def test_accumulator_handles_multiple_parallel_tool_calls() -> None:
    """Some providers emit two tool calls in one turn — interleaved
    `index=0` and `index=1` deltas. They should produce two ToolCalls."""
    buf: dict[int, dict[str, str]] = {}
    _accumulate_tool_call(
        _FakeToolCallDelta(0, "a", _FakeFunction(name="search", arguments='{"q":"x"}')),
        buf,
    )
    _accumulate_tool_call(
        _FakeToolCallDelta(1, "b", _FakeFunction(name="list_folders", arguments="{}")),
        buf,
    )
    calls = list(_finalize_tool_calls(buf))
    assert [c.name for c in calls] == ["search", "list_folders"]
    assert calls[0].id == "a"
    assert calls[1].id == "b"


def test_accumulator_skips_malformed_arguments(caplog) -> None:
    """A malformed JSON arg shouldn't crash the whole turn — just log
    + skip the offending call so the rest still flows through."""
    buf: dict[int, dict[str, str]] = {}
    _accumulate_tool_call(
        _FakeToolCallDelta(0, "bad", _FakeFunction(name="search", arguments="{this isn't json")),
        buf,
    )
    _accumulate_tool_call(
        _FakeToolCallDelta(1, "good", _FakeFunction(name="list_folders", arguments="{}")),
        buf,
    )
    with caplog.at_level(logging.WARNING):
        calls = list(_finalize_tool_calls(buf))
    assert [c.name for c in calls] == ["list_folders"]
    assert any("malformed args" in r.message for r in caplog.records)


def test_accumulator_assigns_synthetic_id_when_missing() -> None:
    """Some providers don't populate `id` on tool-call deltas. We should
    still emit the ToolCall with a generated id so the agent can correlate
    it with the result message."""
    buf: dict[int, dict[str, str]] = {}
    _accumulate_tool_call(
        _FakeToolCallDelta(0, "", _FakeFunction(name="search", arguments="{}")),
        buf,
    )
    [call] = list(_finalize_tool_calls(buf))
    assert call.id.startswith("call_")
    assert call.name == "search"


# --- dim mismatch warning ---


def test_warn_logs_error_on_known_mismatch(caplog) -> None:
    with caplog.at_level(logging.ERROR):
        _warn_if_dim_mismatch("text-embedding-3-small", 768)
    assert any("returns vectors of size 1536" in r.message for r in caplog.records)


def test_warn_logs_info_only_for_unknown_model(caplog) -> None:
    with caplog.at_level(logging.INFO):
        _warn_if_dim_mismatch("private-finetune-v3", 999)
    assert not any(r.levelname == "ERROR" for r in caplog.records)
    assert any("is not known, using 999" in r.message for r in caplog.records)


def test_warn_silent_when_dim_matches(caplog) -> None:
    with caplog.at_level(logging.ERROR):
        _warn_if_dim_mismatch("nomic-embed-text", 768)
    assert not any(r.levelname == "ERROR" for r in caplog.records)


# --- table sanity ---


def test_known_dims_table_has_expected_entries() -> None:
    """Guard against accidental table edits dropping common defaults the
    README BYOM section advertises."""
    assert KNOWN_EMBEDDING_DIMS["nomic-embed-text"] == 768
    assert KNOWN_EMBEDDING_DIMS["text-embedding-3-small"] == 1536
    assert KNOWN_EMBEDDING_DIMS["text-embedding-3-large"] == 3072
    # bge-large is the embed model for our private-cloud deployment;
    # locking it here so a casual edit doesn't break the planned dim.
    assert KNOWN_EMBEDDING_DIMS["bge-large-en-v1.5"] == 1024


# --- auth_mode wiring ---


def test_static_auth_mode_builds_plain_openai_client() -> None:
    """The default static path constructs an OpenAI SDK client directly,
    no custom httpx layer needed. Ensures local Ollama / OpenAI-Inc /
    OpenRouter setups stay zero-overhead."""
    client = _build_openai_client(
        api_key="sk-test", base_url="http://localhost:11434/v1", auth_mode="static"
    )
    assert client.api_key == "sk-test"
    assert str(client.base_url).rstrip("/") == "http://localhost:11434/v1"


def test_static_auth_mode_with_empty_key_uses_placeholder() -> None:
    """OpenAI SDK refuses an empty api_key string. For local Ollama
    where no key is meaningful, we substitute a literal placeholder."""
    client = _build_openai_client(
        api_key="", base_url="http://localhost:11434/v1", auth_mode="static"
    )
    assert client.api_key == "unused"


def test_provider_constructors_accept_auth_mode() -> None:
    """Both provider classes need to thread auth_mode through to
    _build_openai_client. Direct construction (skipping the registry)
    must work for tests."""
    llm = OpenAICompatLLM(
        api_key="k",
        base_url="https://example.com/v1",
        model="m",
        auth_mode="static",
    )
    assert llm.auth_mode == "static"

    emb = OpenAICompatEmbedding(
        api_key="k",
        base_url="https://example.com/v1",
        model="bge-large-en-v1.5",
        dim=1024,
        auth_mode="static",
    )
    assert emb.auth_mode == "static"
    assert emb.dim == 1024


def test_provider_constructors_default_auth_mode_is_static() -> None:
    """Backwards compatibility: existing call sites that don't pass
    auth_mode (Phase A is additive) continue working as before."""
    llm = OpenAICompatLLM(api_key="k", base_url="https://example.com/v1", model="m")
    emb = OpenAICompatEmbedding(api_key="k", base_url="https://example.com/v1", model="m", dim=768)
    assert llm.auth_mode == "static"
    assert emb.auth_mode == "static"
