"""Makes sure searches use the model that made the stored vectors (D-033, D-034)."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from engine.config import Settings, get_settings
from engine.db import get_sessionmaker
from engine.model_choice import check_model_settings, choose_model
from engine.repositories import EmbeddingStateRepository

log = logging.getLogger(__name__)


class EmbeddingMismatchError(RuntimeError):
    """The settings do not fit the stored vectors, so Tride must not start."""


class EmbeddingStateService:
    def __init__(self, session: Session, settings: Settings | None = None) -> None:
        self._session = session
        self._state = EmbeddingStateRepository(session)
        self._settings = settings or get_settings()

    def check(self) -> None:
        """Raise if the configured model or size does not fit the stored vectors.

        Without this, vectors of two models get mixed and search silently gets
        worse. Nothing is sent to the model provider."""
        self._check_size()
        if not self._state.is_available():
            log.warning("embedding model not checked: run the database migrations")
            return
        model = self._model_name()
        self._state.record_if_missing(model)
        recorded = self._state.recorded_model()
        if recorded != model:
            if self._state.has_vectors():
                raise EmbeddingMismatchError(
                    f"The stored documents were prepared for search with the embedding model "
                    f"{recorded!r}, but the settings use {model!r}. Results of different models "
                    f"cannot be compared. Set the model back to {recorded!r}. Only if both names "
                    "mean the same model, run: make accept-embedding-model"
                )
            self._state.replace_model(model)
        self._session.commit()

    def accept_configured_model(self) -> tuple[str | None, str]:
        """Record the configured model name without a check. Returns old and new."""
        previous = self._state.recorded_model()
        model = self._model_name()
        self._state.replace_model(model)
        self._session.commit()
        return previous, model

    def _model_name(self) -> str:
        """Without the provider, because the same model makes the same vectors everywhere."""
        if self._settings.llm_gateway:
            return self._settings.llm_gateway_embedding_model
        return choose_model(self._settings, "embedding").model

    def _check_size(self) -> None:
        stored = self._state.vector_size()
        if stored is None:
            return
        # Gemini and gateways are asked for the stored size. Others return the size of the model.
        if self._settings.llm_gateway:
            return
        choice = choose_model(self._settings, "embedding")
        if choice.provider != "gemini" and choice.size not in (None, stored):
            raise EmbeddingMismatchError(
                f"The embedding model {choice.model!r} returns vectors of size {choice.size}, "
                f"but this database stores size {stored}. Choose a model with size {stored} or "
                "start with an empty database."
            )


def check_embedding_setup() -> None:
    check_model_settings(get_settings())
    with get_sessionmaker()() as session:
        EmbeddingStateService(session).check()
