from __future__ import annotations

import pytest

from engine.config import get_settings
import engine.providers.gemini as gemini
import engine.providers.registry as registry


@pytest.fixture(autouse=True)
def clear_provider_settings() -> None:
    get_settings.cache_clear()
    registry.get_embedding_provider.cache_clear()
    registry.get_llm_provider.cache_clear()
    yield
    get_settings.cache_clear()
    registry.get_embedding_provider.cache_clear()
    registry.get_llm_provider.cache_clear()


def test_resolve_gemini_auth_prefers_configured_api_key(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "local-key")
    monkeypatch.setenv("GCP_PROJECT_ID", "tride-497300")

    assert registry.resolve_gemini_auth() == ("api_key", "local-key")


def test_resolve_gemini_auth_uses_vertex_when_api_key_missing(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("VERTEX_AI_PROJECT", "tride-497300")

    assert registry.resolve_gemini_auth() == ("vertex_ai", "")


def test_gemini_vertex_client_uses_adc_project_and_location(monkeypatch) -> None:
    calls = []

    class FakeClient:
        def __init__(self, **kwargs) -> None:
            calls.append(kwargs)

    monkeypatch.setattr(gemini.genai, "Client", FakeClient)

    provider = gemini.GeminiLLM(
        api_key="",
        model="gemini-2.5-flash",
        auth_mode="vertex_ai",
        project="tride-497300",
        location="us-central1",
    )

    assert provider._client is not None
    assert calls[0].pop("http_options").retry_options.attempts == 1
    assert calls == [
        {
            "vertexai": True,
            "project": "tride-497300",
            "location": "us-central1",
        }
    ]


def test_gemini_vertex_client_requires_project(monkeypatch) -> None:
    class FakeClient:
        def __init__(self, **kwargs) -> None:
            raise AssertionError("client should not be built")

    monkeypatch.setattr(gemini.genai, "Client", FakeClient)
    provider = gemini.GeminiEmbedding(
        api_key="",
        model="gemini-embedding-001",
        dim=768,
        auth_mode="vertex_ai",
        project="",
        location="us-central1",
    )

    with pytest.raises(RuntimeError, match="VERTEX_AI_PROJECT"):
        _ = provider._client


def test_gemini_api_key_client_keeps_local_mode(monkeypatch) -> None:
    calls = []

    class FakeClient:
        def __init__(self, **kwargs) -> None:
            calls.append(kwargs)

    monkeypatch.setattr(gemini.genai, "Client", FakeClient)
    provider = gemini.GeminiLLM(api_key="secret", model="gemini-2.5-flash")

    assert provider._client is not None
    assert calls[0].pop("http_options").retry_options.attempts == 1
    assert calls == [{"api_key": "secret"}]


@pytest.mark.parametrize(
    ("region", "chosen", "expected"),
    [
        ("europe-west4", "", "eu"),
        ("us-central1", "", "us"),
        ("asia-south1", "", "global"),
        ("asia-south1", "eu", "eu"),
        ("global", "", "global"),
    ],
)
def test_language_model_and_embeddings_use_locations_that_offer_them(
    monkeypatch, region, chosen, expected
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("LLM_GATEWAY", "")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")
    monkeypatch.setenv("EMBEDDING_DIM", "768")
    monkeypatch.setenv("VERTEX_AI_PROJECT", "example-project")
    monkeypatch.setenv("VERTEX_AI_LOCATION", region)
    monkeypatch.setenv("VERTEX_AI_LLM_LOCATION", chosen)

    assert registry.get_llm_provider().location == expected
    assert registry.get_embedding_provider().location == region
