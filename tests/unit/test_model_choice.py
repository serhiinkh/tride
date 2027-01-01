"""BASE_MODEL, EMBEDDING_MODEL and DECISION_MODEL, and what they need."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from engine import model_choice
from engine.config import _OLD_NAMES, Settings
from engine.model_choice import MODELS, ModelSettingsError, check_model_settings, choose_model
from engine.providers.gemini import GeminiEmbedding


@pytest.fixture(autouse=True)
def only_these_settings(monkeypatch):
    monkeypatch.delenv("DECISION_MODEL", raising=False)


def _settings(**values) -> Settings:
    empty = dict.fromkeys(("gemini_api_key", "vertex_ai_project", "gcp_project_id"), "")
    return Settings(_env_file=None, **{**empty, **values})


def test_every_listed_model_can_be_chosen_for_its_roles() -> None:
    for model in MODELS:
        for role in model.roles:
            choice = choose_model(_settings(**{f"{role}_model": model.name}), role)
            assert (choice.model, choice.tested) == (model.name, True)
            assert role != "embedding" or choice.size


def test_models_of_different_providers() -> None:
    settings = _settings(
        embedding_model="bge-m3",
        decision_model="gpt-6-luna",
        gemini_api_key="one",
        openai_api_key="two",
        ollama_base_url="http://models/v1",
    )
    check_model_settings(settings)
    picked = [choose_model(settings, role) for role in ("base", "embedding", "decision")]
    assert [choice.provider for choice in picked] == ["gemini", "ollama", "openai"]
    assert picked[2].api_key == "two" and picked[1].base_url == "http://models/v1"


@pytest.mark.parametrize(
    ("base", "decision"),
    [
        ("gemini-4-hydrogen", "gemini-decision-2"),
        ("gpt-6-luna", "gpt-6-luna"),
        ("qwen3.5:4b", None),
        # A private server never gets help from Gemini without a choice.
        ("custom/our-own", None),
    ],
)
def test_decisions_stay_with_the_provider_of_the_base_model(base, decision) -> None:
    choice = choose_model(_settings(base_model=base, gemini_api_key="key"), "decision")
    assert (choice and choice.model) == decision


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({}, "BASE_MODEL is 'gemini-4-hydrogen', which needs GEMINI_API_KEY"),
        ({"gemini_api_key": "k", "decision_model": "gpt-6-luna"}, "needs OPENAI_API_KEY"),
        ({"gemini_api_key": "k", "embedding_model": "gpt-6-luna"}, "cannot be used as EMBEDDING"),
        ({"base_model": "some-new-model"}, "Put the provider in front"),
        ({"base_model": "openai/gpt-6-luna", "decision_model": "custom/x"}, "needs OPENAI_API_KEY"),
        ({"gemini_api_key": "k", "decision_model": "custom/x"}, "cannot come from a custom"),
    ],
)
def test_the_message_says_what_to_change(values, message) -> None:
    with pytest.raises(ModelSettingsError, match=message):
        check_model_settings(_settings(**values))


def test_an_unlisted_model_works_with_a_warning(caplog) -> None:
    check_model_settings(_settings(base_model="gemini/gemini-next", gemini_api_key="k"))
    assert "'gemini-next'. It was not tested with Tride" in caplog.text


def test_a_model_of_two_providers_needs_a_name_only_when_both_are_set_up(monkeypatch) -> None:
    shared = [replace(m, providers=("openai", "custom")) for m in MODELS if m.name == "gpt-6-luna"]
    monkeypatch.setattr(model_choice, "MODELS", shared)
    one = {"base_model": "gpt-6-luna", "custom_base_url": "http://models/v1"}
    assert choose_model(_settings(**one), "base").provider == "custom"
    both = {**one, "openai_api_key": "k"}
    with pytest.raises(ModelSettingsError, match="openai/gpt-6-luna or custom/gpt-6-luna"):
        choose_model(_settings(**both), "base")
    named = {**both, "base_model": "openai/gpt-6-luna"}
    assert choose_model(_settings(**named), "base").provider == "openai"


@pytest.mark.parametrize("name", _OLD_NAMES)
def test_old_names_are_refused(monkeypatch, name) -> None:
    monkeypatch.setenv(name, "")
    Settings(_env_file=None)
    monkeypatch.setenv(name, "value")
    with pytest.raises(ValidationError, match=f"{name} is now {_OLD_NAMES[name]}"):
        Settings(_env_file=None)


def test_the_embedding_model_can_have_its_own_server() -> None:
    settings = _settings(
        embedding_model="bge-large",
        custom_base_url="http://answers/v1",
        custom_embedding_base_url="http://vectors/v1",
        custom_api_key="key",
        custom_google_auth=True,
    )
    choice = choose_model(settings, "embedding")
    assert (choice.base_url, choice.api_key) == ("http://vectors/v1", "key")
    assert choice.auth_mode == "oidc_gcp"


@pytest.mark.parametrize("wrong", [{"LLM_PROVIDER": "gemini"}, {"DATABASE_POOL_SIZE": "my-key"}])
def test_an_error_about_settings_never_shows_their_values(monkeypatch, wrong) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "my-key")
    for name, value in wrong.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    assert "my-key" not in str(error.value)


@pytest.mark.parametrize("vectors, fits", [(2, True), (1, False)])
def test_a_gemini_model_has_to_return_one_vector_for_each_text(vectors: int, fits: bool) -> None:
    sent = []

    def embed_content(**request):
        sent.append(request["contents"])
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1])] * vectors)

    provider = GeminiEmbedding("a-key", "gemini-embedding-2", dim=768)
    provider.__dict__["_client"] = SimpleNamespace(
        models=SimpleNamespace(embed_content=embed_content)
    )
    embed = GeminiEmbedding._embed_one_batch.__wrapped__
    if fits:
        assert embed(provider, ["one", "two"]) == [[0.1], [0.1]]
    else:
        with pytest.raises(ValueError, match="1 vectors for 2 texts"):
            embed(provider, ["one", "two"])
    assert [content.parts[0].text for content in sent[0]] == ["one", "two"]
