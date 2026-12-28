"""Requests that need a provider's SDK client at the same time must share one."""

from __future__ import annotations

import time
from threading import Barrier, Thread
from types import SimpleNamespace

import pytest
from google import genai

from engine.providers import decisions, gemini, openai_compat

THREADS = 4


@pytest.mark.parametrize(
    ("module", "builder", "provider"),
    [
        (gemini, "_build_client", lambda: gemini.GeminiLLM("key", "model")),
        (gemini, "_build_client", lambda: gemini.GeminiEmbedding("key", "model", 768)),
        (genai, "Client", lambda: decisions.GeminiDecisionProvider("key", "model")),
        (openai_compat, "_build_openai_client", lambda: _bare(openai_compat.OpenAICompatLLM)),
        (openai_compat, "_build_openai_client", lambda: _bare(openai_compat.OpenAICompatEmbedding)),
    ],
)
def test_threads_share_one_client(monkeypatch, module, builder, provider) -> None:
    built = []

    def build(*args, **kwargs):
        # Leaves time for every thread to ask before the first client exists.
        time.sleep(0.02)
        built.append(SimpleNamespace())
        return built[-1]

    monkeypatch.setattr(module, builder, build)
    shared, barrier, seen = provider(), Barrier(THREADS), []

    def use() -> None:
        barrier.wait()
        seen.append(shared._client)

    threads = [Thread(target=use) for _ in range(THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(built) == 1
    assert len(seen) == THREADS
    assert all(client is built[0] for client in seen)


def _bare(cls):
    provider = cls.__new__(cls)
    provider.api_key, provider.base_url, provider.auth_mode = "key", "http://localhost", "api_key"
    return provider
