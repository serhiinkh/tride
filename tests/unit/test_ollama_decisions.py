"""Open decision models in Ollama, without Ollama."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from api.agents.citation_check import check_claim, find_claims
from engine.config import get_settings
from engine.providers import decisions
from engine.providers.decisions import OllamaDecisionProvider, get_decision_provider


def _provider(answer) -> tuple[OllamaDecisionProvider, list[dict]]:
    sent: list[dict] = []

    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append({"url": str(request.url), **body})
        answers = {name: answer(name, q) for name, q in body["questions"].items()}
        return httpx.Response(200, json={"answers": answers, "usage": {"input_tokens": 7}})

    provider = OllamaDecisionProvider("http://models:11434/v1/", "tride-d3:2b")
    provider.__dict__["_client"] = httpx.Client(transport=httpx.MockTransport(reply))
    return provider, sent


def test_yes_or_no_question() -> None:
    provider, sent = _provider(lambda name, question: {"type": "noul", "noul": 0.9})
    answer = provider.decide("A text", {"a": {"type": "noul", "instructions": "Is it?"}})["a"]
    assert (answer.choice, answer.p("yes")) == ("yes", 0.9)
    assert sent[0]["url"] == "http://models:11434/v1/systemone"
    assert (sent[0]["model"], sent[0]["state"]) == ("tride-d3:2b", "A text")


@pytest.mark.parametrize(("sentences", "requests"), [(25, 1), (26, 0)])
def test_claims_with_long_sources_stay_unchecked(sentences, requests) -> None:
    answer = {"type": "choice", "choice": "S3", "confidence": 0.9, "probabilities": {"S3": 0.9}}
    provider, sent = _provider(lambda name, question: answer)
    text = " ".join(f"Room {n} is free." for n in range(1, sentences + 1))
    source = SimpleNamespace(filename="rooms.md", content=text)
    claim = find_claims("Room 3 is free [1].", 1)[0]
    result = check_claim(provider, "Rooms?", claim, [source])
    assert len(sent) == requests
    assert result == ({0: "Room 3 is free."} if requests else None)


def test_it_is_used_when_the_settings_say_so(monkeypatch) -> None:
    settings = get_settings().model_copy(
        update={
            "decision_provider": "ollama",
            "chat_decision_model": "tride-d3:2b",
            "openai_base_url": "http://models:11434/v1",
        }
    )
    monkeypatch.setattr(decisions, "get_settings", lambda: settings)
    get_decision_provider.cache_clear()
    try:
        provider = get_decision_provider()
        assert isinstance(provider, OllamaDecisionProvider)
        assert provider.url == "http://models:11434/v1/systemone"
    finally:
        get_decision_provider.cache_clear()
