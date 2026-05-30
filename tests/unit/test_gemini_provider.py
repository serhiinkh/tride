from __future__ import annotations

import pytest

import engine.providers.gemini as gemini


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
    assert calls == [{"api_key": "secret"}]
