from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import langchain_openai
import pytest
from openai import AuthenticationError, OpenAI
from pydantic import ValidationError

from api.agents.graph import chat_model, synthesizer
from engine.config import Settings
from engine.providers import gateway, registry
from engine.providers.base import LlmMessage, ToolSpec, TurnToolCall
from engine.providers.gateway import gateway_context, gateway_headers
from engine.providers.gemini import GeminiEmbedding, GeminiLLM
from engine.providers.openai_compat import OpenAICompatEmbedding, OpenAICompatLLM
from engine.vectors import VectorSet

VECTORS = VectorSet(1, "", 2)


@pytest.fixture
def gateway_settings(monkeypatch):
    settings = Settings(
        _env_file=None,
        llm_gateway="http://gateway.example/v1/",
        llm_gateway_api_key="gateway-only-key",
        llm_gateway_chat_model="chat-alias",
        llm_gateway_embedding_model="embedding-alias",
        llm_gateway_adapter="litellm",
        # Direct settings must never be used in gateway mode.
        base_model="gemini-4-hydrogen",
        embedding_model="gemini-embedding-001",
        gemini_api_key="direct-secret",
        openai_api_key="other-direct-secret",
        custom_google_auth=True,
    )
    for module in (registry, chat_model, synthesizer, gateway):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    registry.get_llm_provider.cache_clear()
    registry.get_embedding_provider.cache_clear()
    yield settings
    registry.get_llm_provider.cache_clear()
    registry.get_embedding_provider.cache_clear()


@pytest.mark.parametrize(
    "url",
    [
        "ftp://host",
        "https://user:pass@host/v1",
        "https://host?v=1",
        "https://host/#key",
        "not-a-url",
        "/",
    ],
)
def test_gateway_rejects_invalid_base_urls(url):
    with pytest.raises(ValidationError, match="LLM_GATEWAY must"):
        Settings(_env_file=None, llm_gateway=url)


def test_gateway_requires_both_model_aliases():
    with pytest.raises(ValidationError, match="LLM_GATEWAY requires"):
        Settings(_env_file=None, llm_gateway="http://gateway.example/v1")


def test_empty_gateway_preserves_direct_provider_selection(gateway_settings):
    gateway_settings.llm_gateway = ""
    assert isinstance(registry.get_llm_provider(), GeminiLLM)
    assert isinstance(registry.get_embedding_provider(VECTORS), GeminiEmbedding)
    gateway_settings.base_model = "gpt-6-luna"
    gateway_settings.embedding_model = "text-embedding-3-small"
    registry.get_llm_provider.cache_clear()
    registry.get_embedding_provider.cache_clear()
    assert registry.get_llm_provider().base_url == gateway_settings.openai_base_url
    assert registry.get_embedding_provider(VECTORS).model == "text-embedding-3-small"


def test_gateway_takes_precedence_for_both_roles_and_streaming(gateway_settings):
    llm = registry.get_llm_provider()
    embedding = registry.get_embedding_provider(VECTORS)
    assert isinstance(llm, OpenAICompatLLM)
    assert isinstance(embedding, OpenAICompatEmbedding)
    assert llm.base_url == embedding.base_url == "http://gateway.example/v1"
    assert llm.api_key == embedding.api_key == "gateway-only-key"
    assert llm.auth_mode == embedding.auth_mode == "static"
    assert llm.model == "chat-alias"
    assert embedding.model == "embedding-alias"
    assert not synthesizer._use_direct_provider()
    model = chat_model.get_synthesizer_chat_model(thinking=True)
    assert model.model_name == "chat-alias"
    assert model.openai_api_base == "http://gateway.example/v1"
    assert model.openai_api_key.get_secret_value() == "gateway-only-key"
    assert model.stream_usage is True


def test_gateway_attribution_is_isolated_and_restored(gateway_settings):
    projects = [uuid4(), uuid4()]

    def headers(project):
        with gateway_context(project, "document.embed"):
            outer = gateway_headers("embedding")
            with gateway_context(uuid4(), "nested"):
                assert _metadata(gateway_headers("generation"))["operation"] == "nested"
            assert _metadata(gateway_headers("embedding"))["project_id"] == str(project)
            return outer

    with ThreadPoolExecutor() as pool:
        results = list(pool.map(headers, projects))
    for project, result in zip(projects, results, strict=True):
        metadata = json.loads(result["x-litellm-spend-logs-metadata"])
        assert metadata["project_id"] == str(project)
        assert metadata["operation"] == "document.embed"
        assert result["x-litellm-enable-message-redaction"] == "true"
    assert _metadata(results[0])["request_id"] != _metadata(results[1])["request_id"]
    assert "project_id" not in _metadata(gateway_headers("generation"))


def _metadata(headers):
    return json.loads(headers["x-litellm-spend-logs-metadata"])


def test_generic_adapter_is_default_and_sends_no_attribution(gateway_settings):
    assert Settings(_env_file=None, llm_gateway="").llm_gateway_adapter == "openai_compat"
    gateway_settings.llm_gateway_adapter = "openai_compat"
    with gateway_context(uuid4(), "chat.plan"):
        assert gateway_headers("generation") == {}
        assert chat_model.get_synthesizer_chat_model().default_headers == {}
    gateway_settings.llm_gateway_adapter = "litellm"
    gateway_settings.llm_gateway = ""
    assert gateway_headers("generation") == {}


def _stream(tool=False):
    delta = (
        {
            "tool_calls": [
                {
                    "index": 0,
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "search", "arguments": '{"query":"hello"}'},
                }
            ]
        }
        if tool
        else {"content": "Hello"}
    )
    chunks = [
        {
            "id": "c",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "chat-alias",
            "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
        },
        {
            "id": "c",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "chat-alias",
            "choices": [
                {"index": 0, "delta": {}, "finish_reason": "tool_calls" if tool else "stop"}
            ],
        },
        {
            "id": "c",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "chat-alias",
            "choices": [],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        },
    ]
    return "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"


@pytest.mark.parametrize("adapter", ["openai_compat", "litellm"])
def test_gateway_wire_requests_cover_chat_tools_embeddings_and_usage(
    gateway_settings, monkeypatch, adapter
):
    gateway_settings.llm_gateway_adapter = adapter
    requests = []

    def handle(request):
        body = json.loads(request.content)
        requests.append((request, body))
        assert request.url.host == "gateway.example"
        assert request.headers["authorization"] == "Bearer gateway-only-key"
        if request.url.path == "/v1/embeddings":
            assert body["dimensions"] == 2
            assert body["encoding_format"] == "float"
            # Providers may return embedding records out of order.
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "model": "embedding-alias",
                    "data": [
                        {"object": "embedding", "index": 1, "embedding": [0.3, 0.4]},
                        {"object": "embedding", "index": 0, "embedding": [0.1, 0.2]},
                    ],
                    "usage": {"prompt_tokens": 2, "total_tokens": 2},
                },
            )
        assert request.url.path == "/v1/chat/completions"
        if body.get("stream"):
            assert body["stream_options"]["include_usage"] is True
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=_stream(tool=bool(body.get("tools"))),
            )
        message = {"role": "assistant", "content": "Hello"}
        if body.get("tools"):
            message["tool_calls"] = [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "search", "arguments": '{"query":"hello"}'},
                }
            ]
        return httpx.Response(
            200,
            json={
                "id": "c",
                "object": "chat.completion",
                "created": 1,
                "model": "chat-alias",
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as http_client:
        original_chat_openai = langchain_openai.ChatOpenAI
        monkeypatch.setattr(
            langchain_openai,
            "ChatOpenAI",
            lambda **kwargs: original_chat_openai(http_client=http_client, **kwargs),
        )
        client = OpenAI(
            api_key="gateway-only-key",
            base_url="http://gateway.example/v1",
            http_client=http_client,
            max_retries=0,
        )
        llm = registry.get_llm_provider()
        llm._client = client
        embedding = registry.get_embedding_provider(VECTORS)
        embedding._client = client
        project = uuid4()
        tools = [
            ToolSpec(
                name="search",
                description="Search",
                parameters_schema={"type": "object", "properties": {"query": {"type": "string"}}},
            )
        ]
        with gateway_context(project, "test.calls"):
            assert llm.generate("system", "hello") == "Hello"
            assert list(llm.stream("system", "hello")) == ["Hello"]
            _, calls = llm.generate_with_tools(
                "system", [LlmMessage(role="user", content="hello")], tools
            )
            assert calls[0].name == "search"
            events = list(
                llm.generate_with_tools_stream(
                    "system", [LlmMessage(role="user", content="hello")], tools
                )
            )
            assert isinstance(events[0], TurnToolCall)
            assert events[0].call.arguments == {"query": "hello"}
            assert embedding.embed(["one", "two"]) == [[0.1, 0.2], [0.3, 0.4]]
            # Exercise LangChain's separate HTTP/stream path with the same gateway.
            model = chat_model.get_synthesizer_chat_model()
            chunks = list(model.stream("hello"))
            assert "".join(c.content for c in chunks) == "Hello"
            assert sum((c.usage_metadata or {}).get("total_tokens", 0) for c in chunks) == 12
        assert len(requests) == 6
        for request, body in requests:
            assert not any(name.startswith(("x-tride-", "tride-")) for name in request.headers)
            if adapter == "litellm":
                metadata = _metadata(request.headers)
                assert metadata["project_id"] == str(project)
                assert metadata["operation"] == "test.calls"
                assert request.headers["x-litellm-enable-message-redaction"] == "true"
            else:
                assert not any(name.startswith("x-litellm-") for name in request.headers)
            assert body["model"] in {"chat-alias", "embedding-alias"}
            assert "direct-secret" not in request.content.decode()


def test_gateway_auth_failure_never_falls_back_to_direct(gateway_settings):
    requests = []

    def reject(request):
        requests.append(request)
        return httpx.Response(
            401, json={"error": {"message": "Invalid gateway key", "type": "authentication_error"}}
        )

    with httpx.Client(transport=httpx.MockTransport(reject)) as http_client:
        llm = registry.get_llm_provider()
        llm._client = OpenAI(
            api_key="bad", base_url=llm.base_url, http_client=http_client, max_retries=0
        )
        with pytest.raises(AuthenticationError):
            list(llm.stream("system", "hello"))
    assert len(requests) == 1
    assert requests[0].url.host == "gateway.example"


def test_gateway_rejects_wrong_embedding_dimensions(gateway_settings):
    def wrong_dimension(request):
        return httpx.Response(
            200,
            json={
                "object": "list",
                "model": "embedding-alias",
                "data": [{"object": "embedding", "index": 0, "embedding": [0.1]}],
                "usage": {"prompt_tokens": 1, "total_tokens": 1},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(wrong_dimension)) as http_client:
        embedding = registry.get_embedding_provider(VECTORS)
        embedding._client = OpenAI(
            api_key="key", base_url=embedding.base_url, http_client=http_client
        )
        with pytest.raises(ValueError, match="size that the database stores"):
            embedding.embed(["one"])
