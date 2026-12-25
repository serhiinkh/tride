"""Makes sure searches use the model that made the stored vectors (D-033, D-034)."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from engine.config import Settings, get_settings
from engine.db import get_sessionmaker
from engine.embedding_sizes import known_embedding_dim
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
        model = self._settings.embedding_model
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
        self._state.replace_model(self._settings.embedding_model)
        self._session.commit()
        return previous, self._settings.embedding_model

    def _check_size(self) -> None:
        stored = self._state.vector_size()
        if stored is None:
            return
        settings = self._settings
        if settings.embedding_dim is not None:
            if settings.embedding_dim != stored:
                raise EmbeddingMismatchError(
                    f"EMBEDDING_DIM is {settings.embedding_dim}, but this database stores vectors "
                    f"of size {stored}. Remove EMBEDDING_DIM to use the stored size."
                )
            return
        # Gemini and gateways are asked for the stored size. Other endpoints
        # return whatever size their model has.
        if settings.llm_gateway or settings.embedding_provider != "openai_compat":
            return
        size = known_embedding_dim(settings.embedding_model)
        if size is not None and size != stored:
            raise EmbeddingMismatchError(
                f"The embedding model {settings.embedding_model!r} returns vectors of size {size}, "
                f"but this database stores size {stored}. Choose a model with size {stored} or "
                "start with an empty database."
            )


def check_embedding_setup() -> None:
    with get_sessionmaker()() as session:
        EmbeddingStateService(session).check()
