from types import SimpleNamespace

import pytest

from engine.providers import gemini
from engine.providers.gemini import GeminiLLM, supports_thinking_level, thinking_level_config


@pytest.mark.parametrize(
    "model, expected",
    [
        ("gemini-4-hydrogen", True),
        ("gemini-helium", True),
        ("gemini-3.5-flash-lite", True),
        ("gemini-2.5-flash", False),
        ("some-other-model", False),
    ],
)
def test_levels_are_only_sent_to_models_that_know_them(model, expected):
    assert supports_thinking_level(model) is expected
    assert (thinking_level_config(model, "low") is not None) is expected


def test_empty_level_leaves_the_choice_to_the_model():
    assert thinking_level_config("gemini-4-hydrogen", "") is None


def _llm(monkeypatch, model):
    calls = []

    def generate_content(**kwargs):
        calls.append(kwargs["config"])
        return SimpleNamespace(text="ok", usage_metadata=None)

    def generate_content_stream(**kwargs):
        calls.append(kwargs["config"])
        return iter([SimpleNamespace(text="ok", usage_metadata=None)])

    client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=generate_content, generate_content_stream=generate_content_stream
        )
    )
    monkeypatch.setattr(gemini, "_build_client", lambda **_: client)
    return GeminiLLM(api_key=f"key-{model}", model=model), calls


def test_generate_thinks_little_on_new_models_and_is_unchanged_on_old_ones(monkeypatch):
    llm, calls = _llm(monkeypatch, "gemini-4-hydrogen")
    assert llm.generate("system", "user") == "ok"
    assert calls[0].thinking_config.thinking_level.value == "LOW"

    llm, calls = _llm(monkeypatch, "gemini-2.5-flash")
    llm.generate("system", "user")
    assert calls[0].thinking_config is None


def test_streamed_answers_follow_the_chat_setting(monkeypatch):
    for level, expected in (("", None), ("medium", "MEDIUM")):
        monkeypatch.setattr(
            gemini, "get_settings", lambda level=level: SimpleNamespace(chat_thinking_level=level)
        )
        llm, calls = _llm(monkeypatch, "gemini-4-hydrogen")
        assert list(llm.stream("system", "user")) == ["ok"]
        config = calls[0].thinking_config
        assert (config.thinking_level.value if config else None) == expected
