"""OpenAI's decision model, without OpenAI."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from openai import OpenAI

from api.agents.citation_check import check_claim, find_claims
from engine.config import get_settings
from engine.providers import decisions
from engine.providers.decisions import OpenAIDecisionProvider, get_decision_provider
from engine.providers.pricing import estimate_cost
from engine.providers.usage import CallUsage

USAGE = {
    "input_tokens": 42,
    "input_tokens_details": {"cached_tokens": 2, "cache_write_tokens": 0},
    "output_tokens": 0,
    "output_tokens_details": {"reasoning_tokens": 0},
    "total_tokens": 42,
}


def _provider(*answers: dict) -> tuple[OpenAIDecisionProvider, list[dict]]:
    sent: list[dict] = []

    def reply(request: httpx.Request) -> httpx.Response:
        sent.append({"url": str(request.url), **json.loads(request.content)})
        return httpx.Response(
            200, json={"model": "gpt-6-luna", "answers": list(answers), "usage": USAGE}
        )

    provider = OpenAIDecisionProvider("a-key", "https://api.openai.com/v1", "gpt-6-luna")
    provider.__dict__["_client"] = OpenAI(
        api_key="a-key",
        base_url=provider.base_url,
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(reply)),
    )
    return provider, sent


def test_questions_and_answers_are_translated() -> None:
    provider, sent = _provider(
        {"type": "predicate", "name": "linked", "probability": 0.2},
        {
            "type": "choice",
            "name": "kind",
            "choice": "b",
            "confidence": 0.7,
            "probabilities": [
                {"value": "a", "probability": 0.3},
                {"value": "b", "probability": 0.7},
            ],
        },
    )
    answers = provider.decide(
        "A text",
        {
            "linked": {"type": "noul", "instructions": "Is it?"},
            "kind": {"type": "choice", "instructions": "Which?", "criteria": {"a": "A", "b": "B"}},
        },
    )
    assert (answers["linked"].choice, answers["linked"].p("yes")) == ("no", 0.2)
    assert (answers["kind"].choice, answers["kind"].p("a")) == ("b", 0.3)
    assert sent == [
        {
            "url": "https://api.openai.com/v1/decisions",
            "model": "gpt-6-luna",
            "input": "A text",
            "prompt_cache_options": {"mode": "explicit"},
            "questions": [
                {"type": "predicate", "name": "linked", "instructions": "Is it?"},
                {
                    "type": "choice",
                    "name": "kind",
                    "instructions": "Which?",
                    "choices": [
                        {"value": "a", "description": "A"},
                        {"value": "b", "description": "B"},
                    ],
                },
            ],
        }
    ]


def test_a_refused_source_check_leaves_the_claim_unchecked() -> None:
    provider, sent = _provider({"type": "refusal", "name": "support"})
    source = SimpleNamespace(filename="rooms.md", content="Room 3 is free.")
    claim = find_claims("Room 3 is free [1].", 1)[0]
    assert check_claim(provider, "Rooms?", claim, [source]) is None
    assert len(sent) == 1


def test_usage_and_price() -> None:
    usage = CallUsage()
    usage.openai_decision(USAGE)
    assert (usage.input_tokens, usage.output_tokens, usage.cached_input_tokens) == (42, 0, 2)
    cost = estimate_cost("openai", "gpt-6-luna", datetime.now(timezone.utc), 1_000, 0, None)
    assert float(cost) == pytest.approx(0.0001)


@pytest.mark.parametrize("gateway", ["", "https://gateway.example.com/v1"])
def test_it_is_used_when_the_settings_say_so(monkeypatch, gateway) -> None:
    settings = get_settings().model_copy(
        update={
            "decision_provider": "openai",
            "chat_decision_model": "gpt-6-luna",
            "llm_provider": "openai_compat",
            "llm_gateway": gateway,
        }
    )
    monkeypatch.setattr(decisions, "get_settings", lambda: settings)
    get_decision_provider.cache_clear()
    try:
        assert isinstance(get_decision_provider(), OpenAIDecisionProvider) == (not gateway)
    finally:
        get_decision_provider.cache_clear()
