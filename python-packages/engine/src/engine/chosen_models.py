"""The answer and decision model that an admin chose in Tride, on top of the server settings.

Every process reads the choice again after a few seconds, so a change needs no restart. Keys
stay in the server settings. The embedding model is changed differently, see
`EmbeddingStateService`.
"""

from __future__ import annotations

import logging
from time import monotonic
from typing import TYPE_CHECKING

from sqlalchemy import select

from engine.db import get_sessionmaker
from engine.model_choice import ModelSettingsError, Role, choose_model, is_set_up
from engine.models import SavedModelChoice

if TYPE_CHECKING:
    from engine.config import Settings

log = logging.getLogger(__name__)

CHANGEABLE: tuple[Role, ...] = ("base", "decision")
_READ_AGAIN_SECONDS = 5

_known: tuple[float, dict[str, str]] | None = None


def with_chosen_models(settings: Settings) -> Settings:
    """Ask this each time instead of keeping the result."""
    # A gateway decides by itself which models there are.
    if settings.llm_gateway:
        return settings
    chosen = {
        f"{role}_model": model
        for role, model in _read_sometimes().items()
        if role in CHANGEABLE and problem_with(settings, role, model) is None
    }
    return settings.model_copy(update=chosen) if chosen else settings


def problem_with(settings: Settings, role: Role, model: str) -> str | None:
    """Why a saved choice cannot be used now. Tride then uses the server setting."""
    try:
        choice = choose_model(settings.model_copy(update={f"{role}_model": model}), role)
    except ModelSettingsError:
        return "unknown"
    if choice is not None and not is_set_up(settings, choice.provider):
        return "no_key"
    return None


def read_again() -> None:
    """After a change in this process."""
    global _known
    _known = None


def _read_sometimes() -> dict[str, str]:
    global _known
    known = _known
    if known is None or monotonic() > known[0]:
        known = _known = (monotonic() + _READ_AGAIN_SECONDS, _read())
    return known[1]


def _read() -> dict[str, str]:
    with get_sessionmaker()() as session:
        rows = session.execute(select(SavedModelChoice.role, SavedModelChoice.model))
        return {role: model for role, model in rows}
