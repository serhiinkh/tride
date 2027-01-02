"""What a new database gets. The rest needs PostgreSQL, see `tests/integration`."""

from __future__ import annotations

import pytest

from engine.config import Settings
from engine.model_choice import stored_embedding_model
from engine.providers import openai_compat, registry


def _settings(**values) -> Settings:
    return Settings(_env_file=None, **{"embedding_model": "gemini/model-a", **values})


def test_old_vectors_keep_their_own_provider() -> None:
    settings = _settings(openai_api_key="key")
    old = stored_embedding_model(settings, "text-embedding-3-small", "openai")
    assert (old.provider, old.api_key) == ("openai", "key")
    # Without a recorded model it is the one from the settings.
    assert stored_embedding_model(settings, "", None).model == "model-a"


@pytest.mark.parametrize(
    ("values", "size"),
    [
        ({"embedding_model": "gemini-embedding-001"}, 768),
        ({"embedding_model": "gemini/a-new-one"}, 768),
        ({"embedding_model": "ollama/bge-m3:latest"}, 1024),
        # Not on the list, so the model is asked.
        ({"embedding_model": "custom/our-own", "custom_base_url": "http://models/v1"}, 5),
    ],
)
def test_size_for_a_new_database(monkeypatch, values: dict, size: int) -> None:
    monkeypatch.setattr(registry, "get_settings", lambda: _settings(**values))
    monkeypatch.setattr(openai_compat, "measure_vector_size", lambda *args: 5)
    assert registry.new_database_vector_size() == size
