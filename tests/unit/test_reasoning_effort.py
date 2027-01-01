"""`OPENAI_REASONING_EFFORT` reaches every request that writes text."""

from __future__ import annotations

import pytest

from api.agents.graph import chat_model
from engine.config import get_settings
from engine.providers import openai_compat


@pytest.mark.parametrize("effort", ["", "none"])
def test_both_connections_send_it_only_when_set(monkeypatch, effort) -> None:
    settings = get_settings().model_copy(
        update={
            "llm_provider": "openai_compat",
            "llm_gateway": "",
            "openai_base_url": "http://models:11434/v1",
            "openai_reasoning_effort": effort,
        }
    )
    monkeypatch.setattr(openai_compat, "get_settings", lambda: settings)
    monkeypatch.setattr(chat_model, "get_settings", lambda: settings)
    llm = openai_compat.OpenAICompatLLM("key", "http://models:11434/v1", "small")
    answer = chat_model.get_synthesizer_chat_model()
    assert llm._request_options().get("reasoning_effort") == (effort or None)
    assert answer.reasoning_effort == (effort or None)
