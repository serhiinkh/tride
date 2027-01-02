"""Lets an admin choose the answer and decision model for the whole installation."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from api.repositories.usage_repository import MODEL_CHECK
from engine.chosen_models import CHANGEABLE, problem_with, read_again, with_chosen_models
from engine.config import Settings, get_settings
from engine.model_choice import MODELS, ModelChoice, Role, choose_model, is_set_up
from engine.models import SavedModelChoice
from engine.providers.decisions import build_decision_provider
from engine.providers.registry import build_llm_provider
from engine.providers.usage_context import usage_context

log = logging.getLogger(__name__)

OFF = "off"
# Models in Ollama and on a server of your own have to be prepared there first, so they stay
# in the server settings.
_OFFERED_PROVIDERS = ("gemini", "openai")


class ModelNotOfferedError(ValueError):
    pass


class ModelDoesNotAnswerError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelOption:
    # What is saved: `openai/gpt-6-luna` or `off`.
    value: str
    model: str
    provider: str | None


@dataclass(frozen=True)
class RoleChoice:
    role: Role
    # None when the server setting counts.
    chosen: str | None
    # The saved choice cannot be used, so the server setting counts.
    problem: Literal["unknown", "no_key"] | None
    server_setting: ModelOption
    options: list[ModelOption]


class ModelChoiceService:
    def __init__(self, session: Session, settings: Settings | None = None) -> None:
        self._session = session
        self._settings = settings or get_settings()

    def list(self) -> list[RoleChoice]:
        """Empty behind a gateway, which has its own list of models."""
        return [] if self._settings.llm_gateway else [self._get(role) for role in CHANGEABLE]

    def _get(self, role: Role) -> RoleChoice:
        saved = self._session.get(SavedModelChoice, role, populate_existing=True)
        # Without DECISION_MODEL, the decisions follow the answer model, also a chosen one.
        others = self._settings if role == "base" else self._with_chosen_base()
        return RoleChoice(
            role=role,
            chosen=saved.model if saved else None,
            problem=problem_with(self._settings, role, saved.model) if saved else None,
            server_setting=_option(choose_model(others, role)),
            options=self._options(role),
        )

    def _with_chosen_base(self) -> Settings:
        chosen = with_chosen_models(self._settings)
        return self._settings.model_copy(update={"base_model": chosen.base_model})

    def _options(self, role: Role) -> list[ModelOption]:
        options = [
            ModelOption(f"{provider}/{model.name}", model.name, provider)
            for model in MODELS
            if role in model.roles and model.offered
            for provider in model.providers
            if provider in _OFFERED_PROVIDERS and is_set_up(self._settings, provider)
        ]
        return [*options, _option(None)] if role == "decision" else options

    def save(self, role: Role, value: str | None, user_id: UUID) -> None:
        """None goes back to the server setting. Another model first has to answer."""
        if self._settings.llm_gateway:
            raise ModelNotOfferedError("The AI gateway decides which models are used.")
        saved = self._session.get(SavedModelChoice, role)
        if value is None:
            if saved:
                self._session.delete(saved)
        else:
            if value not in {option.value for option in self._options(role)}:
                raise ModelNotOfferedError("This model cannot be chosen.")
            self._try(role, value)
            saved = saved or SavedModelChoice(role=role)
            saved.model, saved.updated_by_user_id = value, user_id
            self._session.add(saved)
        self._session.commit()
        read_again()

    def _try(self, role: Role, value: str) -> None:
        if value == OFF:
            return
        settings = self._settings.model_copy(update={f"{role}_model": value})
        # No transaction stays open while the model answers.
        self._session.commit()
        try:
            with usage_context(None, MODEL_CHECK):
                works = _answers(settings) if role == "base" else _decides(settings)
        except Exception as error:
            # The text can hold an address or a key.
            log.warning("the model %s did not answer: %s", value, type(error).__name__)
            works = False
        if not works:
            raise ModelDoesNotAnswerError(
                f"{value.partition('/')[2]} did not answer. Check at the provider that your key "
                "may use this model. Nothing was changed."
            )


def _answers(settings: Settings) -> bool:
    # `generate` repeats a refused request for half a minute, and streaming never does.
    answer = build_llm_provider(settings).stream("Answer with one word.", "Say OK.")
    return bool("".join(answer).strip())


def _decides(settings: Settings) -> bool:
    provider = build_decision_provider(settings)
    question = {"type": "noul", "instructions": "Is this text about an apple?"}
    return provider is not None and "check" in provider.decide("A red apple.", {"check": question})


def _option(choice: ModelChoice | None) -> ModelOption:
    if choice is None:
        return ModelOption(OFF, OFF, None)
    # Without the mark of a prepared copy.
    name = choice.model.removeprefix("tride-")
    return ModelOption(f"{choice.provider}/{choice.model}", name, choice.provider)
