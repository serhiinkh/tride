"""Optional decision-model gate before the research loop."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from api.agents.graph import orchestrator
from engine.config import get_settings
from engine.providers import decisions
from engine.providers.decisions import Decision, _decision
from engine.providers.pricing import estimate_cost
from engine.providers.usage import CallUsage
from tests.unit.test_chat_agent_loop import FakeTools, ScriptedLLM, _citation, _run, _sources


class FakeDecider:
    def __init__(self, route: dict[str, float] | Exception, answered: float = 0.9):
        self.route = route
        self.answered = answered
        self.calls: list[tuple[str, dict]] = []

    def decide(self, input_text, questions):
        self.calls.append((input_text, questions))
        if "route" in questions:
            if isinstance(self.route, Exception):
                raise self.route
            best = max(self.route, key=self.route.get)
            return {"route": Decision(best, self.route[best], dict(self.route))}
        return {
            "answered": Decision(
                "yes", self.answered, {"yes": self.answered, "no": 1 - self.answered}
            )
        }


class RewriteAwareTools(FakeTools):
    def __init__(self, sources_by_query):
        super().__init__(sources_by_query)
        self.rewrites: list[bool] = []

    def __call__(self, ctx, *args, **kwargs):
        self.rewrites.append(ctx.rewrite_queries)
        return super().__call__(ctx, *args, **kwargs)


def _with_decider(monkeypatch, decider):
    monkeypatch.setattr(orchestrator, "get_decision_provider", lambda: decider)


def test_conversational_message_skips_research(monkeypatch):
    decider = FakeDecider({"conversation": 0.9, "lookup": 0.05, "research": 0.05})
    _with_decider(monkeypatch, decider)
    llm = ScriptedLLM([[("answer", {})]])

    update, tools, _ = _run(monkeypatch, llm, question="Thanks!")

    assert llm.requests == []
    assert tools.calls == []
    assert update["evidence"][0].citations == []
    assert "saved_sources" not in decider.calls[0][1]["route"]["criteria"]


def test_saved_sources_count_towards_answering_directly(monkeypatch):
    saved = [_citation("pilot")]
    decider = FakeDecider(
        {"conversation": 0.45, "saved_sources": 0.4, "lookup": 0.1, "research": 0.05}
    )
    _with_decider(monkeypatch, decider)
    llm = ScriptedLLM([[("answer", {})]])

    update, tools, _ = _run(monkeypatch, llm, carried_citations=saved, question="Shorter?")

    assert llm.requests == []
    assert _sources(update) == saved
    assert "[1] pilot.pdf: pilot passage" in decider.calls[0][0]


def test_answered_lookup_needs_no_research_round(monkeypatch):
    found = _citation("budget")
    decider = FakeDecider({"conversation": 0.05, "lookup": 0.85, "research": 0.1}, answered=0.9)
    _with_decider(monkeypatch, decider)
    tools = RewriteAwareTools({"What is the budget?": [found]})
    llm = ScriptedLLM([[("answer", {})]])

    update, _, _ = _run(monkeypatch, llm, tools, question="What is the budget?")

    assert llm.requests == []
    assert tools.calls == [("search", {"query": "What is the budget?", "top_k": 8})]
    # The lookup searches the question itself, so it keeps the history-aware rewrite.
    assert tools.rewrites == [True]
    assert _sources(update) == [found]
    assert "budget passage" in decider.calls[1][0]


def test_unanswered_lookup_continues_research_with_its_results(monkeypatch):
    found = _citation("partial")
    decider = FakeDecider({"conversation": 0.05, "lookup": 0.85, "research": 0.1}, answered=0.3)
    _with_decider(monkeypatch, decider)
    tools = RewriteAwareTools({"Q?": [found]})
    llm = ScriptedLLM([[("search", {"query": "more"})], [("answer", {})]])

    update, _, _ = _run(monkeypatch, llm, tools, question="Q?")

    first_prompt = llm.requests[0]["messages"][-1].content
    assert "Results of a search for the question, already done:" in first_prompt
    assert "[1] <document id=test>\npartial.pdf p.1: partial passage" in first_prompt
    assert tools.rewrites == [True, False]
    assert len(llm.requests) == 2


def test_unsure_gate_researches(monkeypatch):
    _with_decider(monkeypatch, FakeDecider({"conversation": 0.6, "lookup": 0.3, "research": 0.1}))
    llm = ScriptedLLM([[("answer", {})]])

    _, tools, _ = _run(monkeypatch, llm)

    assert len(llm.requests) == 1
    assert tools.calls == []


def test_gate_failure_falls_back_to_research(monkeypatch):
    _with_decider(monkeypatch, FakeDecider(RuntimeError("decisions unavailable")))
    llm = ScriptedLLM([[("answer", {})]])

    _run(monkeypatch, llm)

    assert len(llm.requests) == 1


def test_refused_decisions_research(monkeypatch):
    _with_decider(monkeypatch, SimpleNamespace(decide=lambda text, questions: {}))
    llm = ScriptedLLM([[("answer", {})]])

    _run(monkeypatch, llm, question="Hi")

    assert len(llm.requests) == 1


def test_without_decision_model_the_loop_is_unchanged(monkeypatch):
    _with_decider(monkeypatch, None)
    llm = ScriptedLLM([[("answer", {})]])

    _run(monkeypatch, llm, question="Hi")

    assert len(llm.requests) == 1


def _provider(monkeypatch, model, **env):
    monkeypatch.setenv("CHAT_DECISION_MODEL", model)
    monkeypatch.setenv("GEMINI_API_KEY", "key")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    decisions.get_decision_provider.cache_clear()
    return decisions.get_decision_provider()


def test_decision_model_on_the_gemini_developer_api(monkeypatch):
    provider = _provider(monkeypatch, "gemini-decision-2")
    assert isinstance(provider, decisions.GeminiDecisionProvider)
    assert provider.model == "gemini-decision-2"


@pytest.mark.parametrize(
    "env",
    [
        {
            "LLM_GATEWAY": "https://gateway.example.com/v1",
            "LLM_GATEWAY_CHAT_MODEL": "m",
            "LLM_GATEWAY_EMBEDDING_MODEL": "e",
        },
        {"LLM_PROVIDER": "openai_compat"},
        {"GEMINI_API_KEY": "", "VERTEX_AI_PROJECT": ""},
        # Never "global" when somebody chose one region.
        {
            "GEMINI_API_KEY": "",
            "VERTEX_AI_PROJECT": "demo-project",
            "VERTEX_AI_LLM_LOCATION": "asia-northeast1",
        },
    ],
)
def test_unsupported_setups_research_without_routing(monkeypatch, env):
    assert _provider(monkeypatch, "gemini-decision-2", **env) is None


@pytest.mark.parametrize(
    ("region", "chosen", "area"),
    [
        ("europe-west1", "", "eu"),
        ("us-central1", "", "us"),
        ("europe-west1", "europe-west4", "eu"),
        ("europe-west1", "global", "global"),
        ("asia-northeast1", "", "global"),
    ],
)
def test_decision_model_on_google_cloud(monkeypatch, caplog, region, chosen, area):
    provider = _provider(
        monkeypatch,
        "gemini-decision-2",
        GEMINI_API_KEY="",
        VERTEX_AI_PROJECT="demo-project",
        VERTEX_AI_LOCATION=region,
        VERTEX_AI_LLM_LOCATION=chosen,
    )
    assert (provider.auth_mode, provider.project, provider.location) == (
        "vertex_ai",
        "demo-project",
        area,
    )
    assert "without a data residency commitment" in caplog.text


def test_off_disables_routing(monkeypatch):
    assert _provider(monkeypatch, "off") is None


def test_answers_map_to_probabilities():
    yes_no = _decision(SimpleNamespace(type="noul", noul=0.2, confidence=0.8))
    assert (yes_no.choice, yes_no.p("yes"), yes_no.p("no")) == ("no", 0.2, 0.8)
    choice = _decision(
        SimpleNamespace(
            type="choice", choice="a", confidence=0.7, probabilities={"a": 0.7, "b": 0.3}
        )
    )
    assert (choice.choice, choice.p("b"), choice.p("missing")) == ("a", 0.3, 0.0)


def test_decision_usage_is_input_only_and_priced():
    usage = CallUsage()
    usage.decision(
        SimpleNamespace(total_input_tokens=1_000, total_tokens=1_000, total_cached_tokens=None)
    )
    assert (usage.input_tokens, usage.output_tokens, usage.total_tokens) == (1_000, 0, 1_000)
    cost = estimate_cost("gemini", "gemini-decision-2", datetime.now(timezone.utc), 1_000, 0, None)
    assert float(cost) == pytest.approx(0.0001)
