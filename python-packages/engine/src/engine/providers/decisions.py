"""Decision models: score fixed options instead of generating text.

Gemini decision models (for example `gemini-decision-2`) take one shared input
and answer many independent questions in a single request: yes or no (`noul`),
one of several options (`choice`) or a rubric level (`score`). They return
calibrated probabilities, bill input tokens only, and answer in well under a
second, which suits routing decisions that would otherwise cost a full
generative request.

Only the Gemini Developer API exposes them (API key, `v1beta`). Other setups
(Vertex AI, OpenAI-compatible providers, gateways) get no decision provider,
and chat researches every message. Asking the chat model instead was measured
on the chat benchmark (2026-12-22): it saved about 6 percent, was slower on
average and wrongly skipped research on a multi-step question.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING, Any

from engine.providers._shared_client import shared_client
from engine.config import get_settings
from engine.providers.registry import resolve_gemini_auth
from engine.providers.usage import model_call

if TYPE_CHECKING:
    from google import genai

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


class GeminiDecisionProvider:
    def __init__(self, api_key: str, model: str) -> None:
        self.api_key = api_key
        self.model = model

    @shared_client
    def _client(self) -> genai.Client:
        # lazy: slow to load, and only chat routing needs it
        from google import genai
        from google.genai import types

        return genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(
                api_version="v1beta", retry_options=types.HttpRetryOptions(attempts=1)
            ),
        )

    def decide(self, input_text: str, questions: dict[str, dict[str, Any]]) -> dict[str, Decision]:
        """Answer every question about `input_text` in one request."""
        with model_call(
            provider="gemini", model=self.model, kind="decision", pricing_provider="gemini"
        ) as usage:
            result = self._client.decisions.create(
                model=self.model, input=input_text, questions=questions
            )
            usage.decision(getattr(result, "usage", None))
        return {name: _decision(answer) for name, answer in result.answers.items()}


def _decision(answer: Any) -> Decision:
    if getattr(answer, "type", None) == "noul":
        yes = float(answer.noul)
        return Decision(
            choice="yes" if yes >= 0.5 else "no",
            confidence=max(yes, 1 - yes),
            probabilities={"yes": yes, "no": 1 - yes},
        )
    probabilities = {str(k): float(v) for k, v in (answer.probabilities or {}).items()}
    return Decision(
        choice=str(answer.choice), confidence=float(answer.confidence), probabilities=probabilities
    )


@cache
def get_decision_provider() -> GeminiDecisionProvider | None:
    """The decision provider for chat routing, or None when routing is off or
    the setup cannot use a decision model."""
    settings = get_settings()
    model = settings.chat_decision_model.strip()
    if model in ("", "off"):
        return None
    auth_mode, api_key = resolve_gemini_auth()
    if settings.llm_gateway or settings.llm_provider != "gemini" or auth_mode != "api_key":
        log.info(
            "decision model %s needs the Gemini Developer API (an API key, without a "
            "gateway). Chat researches every message instead.",
            model,
        )
        return None
    return GeminiDecisionProvider(api_key=api_key, model=model)
