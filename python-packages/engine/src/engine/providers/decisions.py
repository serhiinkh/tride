"""Decision models: score fixed options instead of generating text.

Gemini decision models (for example `gemini-decision-2`) take one shared input
and answer many independent questions in a single request: yes or no (`noul`),
one of several options (`choice`) or a rubric level (`score`). They return
calibrated probabilities, bill input tokens only, and answer in well under a
second, which suits routing decisions that would otherwise cost a full
generative request.

The Gemini Developer API has them, and Google Cloud as a preview since 2026-12-15.
There Google makes no data residency commitment yet, also not for "eu", so the docs and
the Models page warn about it. Remove the warning when the model is released.
OpenAI has a Decisions API too, with other names for the same kinds of questions. Ollama
runs open decision models. Other OpenAI-compatible providers and gateways get no decision
provider, and chat then researches every message. Asking the chat model instead was measured
on the chat benchmark (2026-12-22): it saved about 6 percent, was slower on
average and wrongly skipped research on a multi-step question.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import cache
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import urlparse

import httpx

from engine.providers._shared_client import shared_client
from engine.chosen_models import with_chosen_models
from engine.config import Settings, get_settings
from engine.model_choice import choose_model
from engine.providers.registry import resolve_gemini_auth, vertex_llm_location
from engine.providers.usage import model_call

if TYPE_CHECKING:
    from google import genai
    from openai import OpenAI

    from engine.providers.gemini import GeminiAuthMode

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Decision:
    """One answered question. `probabilities` maps each option to its
    probability. For a yes or no question the options are "yes" and "no"."""

    choice: str
    confidence: float
    probabilities: dict[str, float] = field(default_factory=dict)

    def p(self, option: str) -> float:
        return self.probabilities.get(option, 0.0)


class DecisionProvider(Protocol):
    max_options: int
    """The most options that one `choice` question can have."""

    def decide(self, input_text: str, questions: dict[str, dict[str, Any]]) -> dict[str, Decision]:
        """The answers by question name. One that the model refused is missing."""
        ...


class GeminiDecisionProvider:
    max_options = 255

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        auth_mode: GeminiAuthMode = "api_key",
        project: str = "",
        location: str = "",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.auth_mode = auth_mode
        self.project = project
        self.location = location

    @shared_client
    def _client(self) -> genai.Client:
        # lazy: slow to load, and most requests need no model
        from google import genai
        from google.genai import types

        retry = types.HttpRetryOptions(attempts=1)
        if self.auth_mode == "vertex_ai":
            return genai.Client(
                vertexai=True,
                project=self.project,
                location=self.location,
                http_options=types.HttpOptions(retry_options=retry),
            )
        return genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(api_version="v1beta", retry_options=retry),
        )

    def decide(self, input_text: str, questions: dict[str, dict[str, Any]]) -> dict[str, Decision]:
        """Answer every question about `input_text` in one request."""
        with model_call(
            provider="gemini" if self.auth_mode == "api_key" else "vertex_ai",
            model=self.model,
            kind="decision",
            pricing_provider="gemini" if self.auth_mode == "api_key" else "vertex_ai",
        ) as usage:
            result = self._client.decisions.create(
                model=self.model, input=input_text, questions=questions
            )
            usage.decision(getattr(result, "usage", None))
        return {name: _decision(answer) for name, answer in result.answers.items()}


class OpenAIDecisionProvider:
    max_options = 255

    def __init__(self, api_key: str, base_url: str, model: str) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.model = model

    @shared_client
    def _client(self) -> OpenAI:
        # lazy: slow to load, and most requests need no model
        from openai import OpenAI

        return OpenAI(api_key=self.api_key, base_url=self.base_url, max_retries=0, timeout=30)

    def decide(self, input_text: str, questions: dict[str, dict[str, Any]]) -> dict[str, Decision]:
        """Answer every question about `input_text` in one request."""
        official = urlparse(self.base_url).hostname == "api.openai.com"
        with model_call(
            provider="openai_compat",
            model=self.model,
            kind="decision",
            pricing_provider="openai" if official else None,
        ) as usage:
            result = self._client.decisions.create(
                model=self.model,
                input=input_text,
                questions=[_openai_question(name, q) for name, q in questions.items()],
                # Writing to the cache costs extra, and these texts are rarely sent twice.
                prompt_cache_options={"mode": "explicit"},
            )
            usage.openai_decision(result.usage)
        return {
            answer.name: _openai_decision(answer)
            for answer in result.answers
            if answer.type != "refusal"
        }


def _openai_question(name: str, question: dict[str, Any]) -> dict[str, Any]:
    same = {"name": name, "instructions": question["instructions"]}
    if question["type"] == "noul":
        return {"type": "predicate", **same}
    if question["type"] != "choice":
        raise ValueError(f"unknown decision question type {question['type']!r}")
    choices = [{"value": key, "description": text} for key, text in question["criteria"].items()]
    return {"type": "choice", **same, "choices": choices}


def _openai_decision(answer: Any) -> Decision:
    if answer.type == "predicate":
        return _yes_or_no(answer.probability)
    return Decision(
        choice=str(answer.choice),
        confidence=answer.confidence,
        probabilities={str(option.value): option.probability for option in answer.probabilities},
    )


class OllamaDecisionProvider:
    """Open decision models in Ollama, through `/v1/systemone` next to its OpenAI-compatible API."""

    max_options = 26

    def __init__(self, base_url: str, model: str) -> None:
        self.url = f"{base_url.rstrip('/')}/systemone"
        self.model = model

    @shared_client
    def _client(self) -> httpx.Client:
        # The first request also loads the model.
        return httpx.Client(timeout=httpx.Timeout(120, connect=10))

    def decide(self, input_text: str, questions: dict[str, dict[str, Any]]) -> dict[str, Decision]:
        """Answer every question about `input_text` in one request."""
        with model_call(provider="openai_compat", model=self.model, kind="decision") as usage:
            response = self._client.post(
                self.url, json={"model": self.model, "state": input_text, "questions": questions}
            )
            response.raise_for_status()
            result = response.json()
            tokens = (result.get("usage") or {}).get("input_tokens")
            usage.decision({"total_input_tokens": tokens, "total_tokens": tokens})
        return {
            name: _decision(SimpleNamespace(**answer)) for name, answer in result["answers"].items()
        }


def _yes_or_no(yes: float) -> Decision:
    return Decision(
        choice="yes" if yes >= 0.5 else "no",
        confidence=max(yes, 1 - yes),
        probabilities={"yes": yes, "no": 1 - yes},
    )


def _decision(answer: Any) -> Decision:
    if getattr(answer, "type", None) == "noul":
        return _yes_or_no(float(answer.noul))
    probabilities = {str(k): float(v) for k, v in (answer.probabilities or {}).items()}
    return Decision(
        choice=str(answer.choice), confidence=float(answer.confidence), probabilities=probabilities
    )


def get_decision_provider() -> DecisionProvider | None:
    """None when it is off or the setup has no decision model. An admin can change it while
    Tride runs."""
    settings = with_chosen_models(get_settings())
    return _decision_provider(settings.base_model, settings.decision_model)


@cache
def _decision_provider(base_model: str, decision_model: str) -> DecisionProvider | None:
    values = {"base_model": base_model, "decision_model": decision_model}
    return build_decision_provider(get_settings().model_copy(update=values))


def build_decision_provider(settings: Settings) -> DecisionProvider | None:
    choice = choose_model(settings, "decision")
    if choice is None:
        return None
    model = choice.model
    if choice.provider == "ollama":
        return OllamaDecisionProvider(choice.base_url, model)
    if settings.llm_gateway:
        log.info("decision model %s does not work behind a gateway, so it is not used", model)
        return None
    if choice.provider == "openai":
        return OpenAIDecisionProvider(choice.api_key, choice.base_url, model)
    auth_mode, api_key = resolve_gemini_auth()
    if auth_mode == "api_key":
        return GeminiDecisionProvider(api_key=api_key, model=model)
    project, location = settings.vertex_ai_project or settings.gcp_project_id, _location()
    if not project or location is None:
        log.info("decision model %s is not available at this Google Cloud location", model)
        return None
    log.warning(
        "decision model %s is a preview on Google Cloud, without a data residency commitment. "
        "Set DECISION_MODEL=off to stop using it.",
        model,
    )
    return GeminiDecisionProvider(
        api_key="", model=model, auth_mode=auth_mode, project=project, location=location
    )


def _location() -> str | None:
    """The area of the language model. Single regions have no decision model, and one outside
    of the EU and the US was chosen on purpose, so never use "global" instead."""
    location = vertex_llm_location()
    area = {"europe": "eu", "us": "us"}.get(location.split("-")[0], location)
    return area if area in ("eu", "us", "global") else None
