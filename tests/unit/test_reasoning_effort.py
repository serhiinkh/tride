"""Models that answer better without reasoning get that with every request that writes text."""

from __future__ import annotations

import pytest

from api.agents.graph import chat_model
from engine.config import Settings
from engine.providers import registry


@pytest.mark.parametrize(
    ("model", "effort"),
    [
        ("gpt-6-luna", "none"),
        ("openai/another-model", None),
        ("ollama/any-model", "none"),
        ("custom/our-own", None),
    ],
)
def test_both_connections_send_it_only_when_the_model_needs_it(monkeypatch, model, effort) -> None:
    settings = Settings(
        _env_file=None,
        base_model=model,
        ollama_base_url="http://models:11434/v1",
        custom_base_url="http://models/v1",
    )
    monkeypatch.setattr(registry, "get_settings", lambda: settings)
    monkeypatch.setattr(chat_model, "get_settings", lambda: settings)
    registry.get_llm_provider.cache_clear()
    try:
        llm = registry.get_llm_provider()
    finally:
        registry.get_llm_provider.cache_clear()
    assert llm._request_options().get("reasoning_effort") == effort
    assert chat_model.get_synthesizer_chat_model().reasoning_effort == effort
