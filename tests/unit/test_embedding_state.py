"""Tride refuses to start when the embedding settings do not fit the stored
vectors (D-033, D-034)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from engine.config import Settings
from engine.services import EmbeddingMismatchError, EmbeddingStateService


class FakeState:
    def __init__(self, *, recorded=None, size=768, vectors=True, available=True) -> None:
        self.recorded, self.size, self.vectors, self.available = recorded, size, vectors, available

    def is_available(self) -> bool:
        return self.available

    def vector_size(self) -> int | None:
        return self.size

    def has_vectors(self) -> bool:
        return self.vectors

    def recorded_model(self) -> str | None:
        return self.recorded

    def record_if_missing(self, model: str) -> None:
        self.recorded = self.recorded or model

    def replace_model(self, model: str) -> None:
        self.recorded = model


def _settings(**values) -> Settings:
    defaults = {"embedding_dim": None, "embedding_provider": "gemini", "llm_gateway": ""}
    return Settings(_env_file=None, **{**defaults, "gemini_embed_model": "model-a", **values})


def _check(state: FakeState, **values) -> str | None:
    service = EmbeddingStateService(SimpleNamespace(commit=lambda: None), _settings(**values))
    service._state = state
    service.check()
    return state.recorded


def test_first_start_records_the_model_and_later_starts_pass() -> None:
    state = FakeState()
    assert _check(state) == "model-a"
    assert _check(state) == "model-a"


def test_another_model_is_refused_once_vectors_are_stored() -> None:
    state = FakeState(recorded="model-a")
    with pytest.raises(EmbeddingMismatchError, match="Set the model back to 'model-a'"):
        _check(state, gemini_embed_model="model-b")
    assert state.recorded == "model-a"


def test_another_model_is_fine_while_nothing_is_stored() -> None:
    state = FakeState(recorded="model-a", vectors=False)
    assert _check(state, gemini_embed_model="model-b") == "model-b"


def test_a_missing_table_does_not_stop_tride() -> None:
    assert _check(FakeState(available=False)) is None


def test_a_wrong_size_is_refused_even_before_vectors_are_stored() -> None:
    state = FakeState(vectors=False)
    with pytest.raises(EmbeddingMismatchError, match="Remove EMBEDDING_DIM"):
        _check(state, embedding_dim=1536)
    direct = {
        "embedding_provider": "openai_compat",
        "openai_embed_model": "openai/text-embedding-3-small",
    }
    with pytest.raises(
        EmbeddingMismatchError, match="size 1536, but this database stores size 768"
    ):
        _check(state, **direct)
    # A gateway is asked for the stored size.
    gateway = {
        "llm_gateway": "https://gateway.example.com/v1",
        "llm_gateway_chat_model": "chat",
        "llm_gateway_embedding_model": "text-embedding-3-small",
    }
    assert _check(state, **direct, **gateway) == "text-embedding-3-small"


@pytest.mark.parametrize(
    ("values", "size"),
    [
        ({}, 768),
        ({"embedding_dim": " "}, 768),
        ({"embedding_dim": "1536"}, 1536),
        ({"embedding_provider": "openai_compat", "openai_embed_model": "bge-m3:latest"}, 1024),
    ],
)
def test_size_for_a_new_database(values: dict, size: int) -> None:
    assert _settings(**values).initial_embedding_dim() == size


def test_a_new_database_needs_the_size_of_an_unknown_model() -> None:
    settings = _settings(embedding_provider="openai_compat", openai_embed_model="our-own")
    with pytest.raises(ValueError, match="Set EMBEDDING_DIM"):
        settings.initial_embedding_dim()
