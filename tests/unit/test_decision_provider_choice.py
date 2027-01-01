"""The decision model can come from another provider than the answers."""

from __future__ import annotations

import pytest

from engine.config import Settings
from engine.providers import decisions, registry
from engine.providers.decisions import (
    GeminiDecisionProvider,
    OllamaDecisionProvider,
    OpenAIDecisionProvider,
)


def _pick(monkeypatch, **values):
    for name in ("DECISION_PROVIDER", "LLM_PROVIDER", "LLM_GATEWAY", "CHAT_DECISION_MODEL"):
        monkeypatch.delenv(name, raising=False)
    values = {"openai_base_url": "https://answers.example/v1", "openai_api_key": "one", **values}
    settings = Settings(_env_file=None, **values)
    monkeypatch.setattr(decisions, "get_settings", lambda: settings)
    monkeypatch.setattr(registry, "get_settings", lambda: settings)
    decisions.get_decision_provider.cache_clear()
    return decisions.get_decision_provider()


@pytest.mark.parametrize(
    "google", [{"gemini_api_key": "key"}, {"gcp_project_id": "p", "vertex_ai_location": "us"}]
)
def test_a_private_server_never_gets_gemini_by_default(monkeypatch, google) -> None:
    assert _pick(monkeypatch, llm_provider="openai_compat", **google) is None


def test_gemini_can_decide_next_to_another_answer_model(monkeypatch) -> None:
    provider = _pick(
        monkeypatch, llm_provider="openai_compat", decision_provider="gemini", gemini_api_key="key"
    )
    assert isinstance(provider, GeminiDecisionProvider)


def test_openai_can_decide_next_to_gemini(monkeypatch) -> None:
    provider = _pick(
        monkeypatch,
        decision_provider="openai",
        chat_decision_model="gpt-6-luna",
        openai_decision_base_url="https://decisions.example/v1",
        openai_decision_api_key="two",
    )
    assert isinstance(provider, OpenAIDecisionProvider)
    assert (provider.base_url, provider.api_key) == ("https://decisions.example/v1", "two")


def test_the_shared_address_and_key_are_the_default(monkeypatch) -> None:
    provider = _pick(monkeypatch, decision_provider="openai", chat_decision_model="gpt-6-luna")
    assert (provider.base_url, provider.api_key) == ("https://answers.example/v1", "one")
    provider = _pick(
        monkeypatch,
        decision_provider="ollama",
        chat_decision_model="d3:2b",
        openai_decision_base_url="http://localhost:11434/v1",
    )
    assert isinstance(provider, OllamaDecisionProvider)
    assert provider.url == "http://localhost:11434/v1/systemone"
