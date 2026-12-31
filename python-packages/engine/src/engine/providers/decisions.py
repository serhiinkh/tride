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
OpenAI-compatible providers and gateways get no decision provider, and chat then
researches every message. Asking the chat model instead was measured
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
from engine.providers.registry import resolve_gemini_auth, vertex_llm_location
from engine.providers.usage import model_call

if TYPE_CHECKING:
    from google import genai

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


class GeminiDecisionProvider:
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
    """None when it is off or the setup has no decision model."""
    settings = get_settings()
    model = settings.chat_decision_model.strip()
    if model in ("", "off"):
        return None
    auth_mode, api_key = resolve_gemini_auth()
    if settings.llm_gateway or settings.llm_provider != "gemini":
        log.info("decision model %s needs Gemini without a gateway, so it is not used", model)
        return None
    if auth_mode == "api_key":
        return GeminiDecisionProvider(api_key=api_key, model=model)
    project, location = settings.vertex_ai_project or settings.gcp_project_id, _location()
    if not project or location is None:
        log.info("decision model %s is not available at this Google Cloud location", model)
        return None
    log.warning(
        "decision model %s is a preview on Google Cloud, without a data residency commitment. "
        "Set CHAT_DECISION_MODEL=off to stop using it.",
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
