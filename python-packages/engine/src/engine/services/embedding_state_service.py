"""Makes sure searches use the model that made the stored vectors (D-033, D-034), and changes
the embedding model without adding the documents again.

Tride keeps searching with the old model while the worker makes the new vectors from the stored
text. When every text has one, search changes for everybody at once.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from sqlalchemy.orm import Session

from engine.config import Settings, get_settings
from engine.db import get_sessionmaker
from engine.model_choice import (
    GEMINI_EMBEDDING_SIZE,
    NEEDS,
    ModelSettingsError,
    check_model_settings,
    choose_model,
    is_set_up,
    stored_embedding_model,
)
from engine.providers import get_embedding_provider
from engine.providers.pricing import estimate_cost
from engine.providers.usage_context import usage_context
from engine.queues import get_queue
from engine.readers import all_files
from engine.repositories import EmbeddingStateRepository, JobRepository
from engine.vectors import KINDS, VectorSet

log = logging.getLogger(__name__)

PREPARE_TASK = "prepare_embeddings_job"
DELETE_TASK = "delete_embeddings_job"
_AT_ONCE = 100
_DELETED_AT_ONCE = 1_000
# Short, because a local worker does one job at a time and new files wait for it.
_JOB_SECONDS = 20


class EmbeddingMismatchError(RuntimeError):
    """The settings do not fit the stored vectors, so Tride must not start."""


class EmbeddingChangeError(ValueError):
    """This cannot be done now. The message is for the administrator."""


@dataclass(frozen=True)
class OldVectors:
    id: int
    model: str
    texts: int
    deleting: bool


@dataclass(frozen=True)
class EmbeddingStatus:
    # waiting: another model is in the settings and nothing was started.
    # stopped: the work failed several times and needs somebody to start it again.
    state: Literal["current", "waiting", "preparing", "stopped"]
    model: str
    next_model: str | None
    texts: int
    ready: int
    estimated_tokens: int | None
    estimated_cost_usd: str | None
    seconds_left: int | None
    old: list[OldVectors]


class EmbeddingStateService:
    def __init__(self, session: Session, settings: Settings | None = None) -> None:
        self._session = session
        self._state = EmbeddingStateRepository(session)
        self._jobs = JobRepository(session)
        self._settings = settings or get_settings()

    # --- At the start ---

    def check(self) -> None:
        """Raise if search cannot work with these settings. Nothing is sent to a provider."""
        if not self._state.is_available():
            log.warning("embedding model not checked: run the database migrations")
            return
        model, provider, size = self._configured()
        self._state.record_if_missing(model)
        self._state.lock()
        active = self._state.active()
        if active.model == model and self._fits(size, active):
            if active.provider != provider:
                self._name(active, model, provider)
        elif not self._state.has_vectors(active):
            self._use_empty(active, model, provider, size)
        elif active.model == model:
            raise EmbeddingMismatchError(
                f"The embedding model {model!r} returns vectors of size {size}, but the stored "
                f"documents have size {active.size}. Choose a model with size {active.size}."
            )
        else:
            self._check_old_model(active, model)
            log.warning(
                "search still uses the embedding model %r. Prepare the documents for %r under "
                "Administration, Models.",
                active.model,
                model,
            )
        self._session.commit()

    def _configured(self) -> tuple[str, str | None, int | None]:
        """Model, provider and vector size. The size is None when it is free or not known."""
        if self._settings.llm_gateway:
            return self._settings.llm_gateway_embedding_model, None, None
        choice = choose_model(self._settings, "embedding")
        # Gemini is asked for the stored size.
        size = None if choice.provider == "gemini" else choice.size
        return choice.model, choice.provider, size

    def _fits(self, size: int | None, vectors: VectorSet) -> bool:
        return size in (None, vectors.size)

    def _name(self, vectors: VectorSet, model: str, provider: str | None) -> None:
        if vectors.in_columns:
            self._state.name_columns(model, provider)
        else:
            self._state.rename(vectors.id, model, provider)

    def _use_empty(
        self, active: VectorSet, model: str, provider: str | None, size: int | None
    ) -> None:
        """Nothing is stored yet, so there is nothing to prepare."""
        if self._fits(size, active):
            self._name(active, model, provider)
            return
        row = self._state.lock()
        row.active_set_id = self._state.add(model, provider, size).id
        self._session.flush()

    def _check_old_model(self, active: VectorSet, model: str) -> None:
        back = f"Set the embedding model back to {active.model!r}"
        if self._settings.llm_gateway:
            raise EmbeddingMismatchError(
                f"The stored documents were prepared for search with the embedding model "
                f"{active.model!r}, but the gateway uses {model!r}. {back}. Only if both names "
                "mean the same model, run: make accept-embedding-model"
            )
        try:
            old = stored_embedding_model(self._settings, active.model, active.provider)
        except ModelSettingsError as error:
            raise EmbeddingMismatchError(
                f"The stored documents were prepared for search with the embedding model "
                f"{active.model!r}, but Tride does not know its provider. {back} and start Tride "
                "once. Then you can change it. Only if both names mean the same model, run: "
                "make accept-embedding-model"
            ) from error
        if not is_set_up(self._settings, old.provider):
            raise EmbeddingMismatchError(
                f"Search still uses the embedding model {active.model!r}, which needs "
                f"{NEEDS[old.provider]}. Keep it until the documents are prepared for {model!r}."
            )

    def accept_configured_model(self) -> tuple[str | None, str]:
        """Record the configured model name without a check. Returns old and new."""
        model, provider, _ = self._configured()
        previous = self._state.recorded_model()
        self._state.record_if_missing(model)
        self._state.lock()
        active = self._state.active()
        self._name(active, model, provider)
        self._session.commit()
        return (active.model if previous else None), model

    # --- For administrators ---

    def status(self) -> EmbeddingStatus:
        with all_files(self._session):
            return self._status()

    def _status(self) -> EmbeddingStatus:
        active, target = self._state.active(), self._state.next()
        model, provider, _ = self._configured()
        texts = self._state.count(active)
        busy = self._jobs.open_payloads(DELETE_TASK)
        old = [
            OldVectors(row.id, row.model, count, {"set_id": row.id} in busy)
            for row in self._state.sets()
            if row.id != active.id
            and (target is None or row.id != target.id)
            and (count := self._state.count(row))
        ]
        is_waiting = target is None and active.model not in ("", model)
        if target is None and not is_waiting:
            return EmbeddingStatus("current", active.model or model, None, texts, texts, *_NO, old)
        if target is None:
            # Vectors from an earlier try are used again.
            target = self._find(model, active) or VectorSet(id=-1, model=model, size=0)
            missing, tokens = self._state.missing(active, target)
            cost = self._cost(provider, model, tokens)
            return EmbeddingStatus(
                "waiting", active.model, model, texts, texts - missing, tokens, cost, None, old
            )
        missing, _ = self._state.missing(active, target)
        ready = texts - missing
        runs = bool(self._jobs.open_payloads(PREPARE_TASK))
        return EmbeddingStatus(
            "preparing" if runs else "stopped",
            active.model,
            target.model,
            texts,
            ready,
            None,
            None,
            self._seconds_left(ready, missing) if runs else None,
            old,
        )

    def _find(self, model: str, active: VectorSet) -> VectorSet | None:
        found = [row for row in self._state.sets() if row.model == model and row.id != active.id]
        return found[-1] if found else None

    def _cost(self, provider: str | None, model: str, tokens: int) -> str | None:
        """None when Tride does not know the price."""
        if provider == "ollama":
            return "0"
        if provider == "gemini" and not self._settings.gemini_api_key:
            provider = "vertex_ai"
        cost = estimate_cost(provider, model, datetime.now(timezone.utc), tokens, 0, 0)
        return None if cost is None else str(cost)

    def _seconds_left(self, ready: int, missing: int) -> int | None:
        row = self._state.state()
        done = ready - row.started_with
        if row.started_at is None or done <= 0:
            return None
        passed = (datetime.now(timezone.utc) - row.started_at).total_seconds()
        return round(passed / done * missing)

    def start(self) -> None:
        """Begin to prepare the stored texts for the model in the settings, or go on after the
        work stopped."""
        with all_files(self._session):
            self._start()

    def _start(self) -> None:
        model, provider, _ = self._configured()
        size = self._size_of_new_set(model)
        row = self._state.lock()
        active, target = self._state.active(), self._state.next()
        if target is None:
            if row is None or active.model == model:
                raise EmbeddingChangeError("Search already uses the model from the settings.")
            target = self._find(model, active) or self._state.add(model, provider, size)
            if target.provider != provider:
                self._name(target, model, provider)
        elif self._jobs.open_payloads(PREPARE_TASK):
            return
        missing, _ = self._state.missing(active, target)
        row.next_set_id = target.id
        row.started_at = datetime.now(timezone.utc)
        row.started_with = self._state.count(active) - missing
        self._enqueue_step(row, target)
        self._session.commit()

    def _size_of_new_set(self, model: str) -> int:
        if self._settings.llm_gateway:
            raise EmbeddingChangeError("Models behind a gateway cannot be changed here yet.")
        choice = choose_model(self._settings, "embedding")
        if choice.provider == "gemini":
            return GEMINI_EMBEDDING_SIZE
        if choice.size:
            return choice.size
        # lazy: slow to load, and most requests need no model
        from engine.providers.openai_compat import measure_vector_size

        try:
            return measure_vector_size(
                choice.api_key, choice.base_url, choice.model, choice.auth_mode
            )
        except Exception as error:
            log.warning("the embedding model %s did not answer: %s", model, type(error).__name__)
            raise EmbeddingChangeError(f"The model {model} did not answer. Try again.") from error

    def cancel(self) -> None:
        """Search stays as it is. The new vectors stay too, until somebody deletes them."""
        row = self._state.lock()
        if row is not None and row.next_set_id is not None:
            row.next_set_id = None
            row.step += 1
        self._session.commit()

    def delete_old(self, set_id: int) -> None:
        self._state.lock(shared=True)
        vectors = self._unused(set_id)
        with all_files(self._session):
            is_empty = vectors is None or not self._state.has_vectors(vectors)
        if is_empty:
            raise EmbeddingChangeError("These vectors are in use or were deleted already.")
        if {"set_id": set_id} not in self._jobs.open_payloads(DELETE_TASK):
            get_queue().enqueue_with(self._session, DELETE_TASK, {"set_id": set_id})
        self._session.commit()

    def _unused(self, set_id: int) -> VectorSet | None:
        used = {self._state.active().id}
        if (target := self._state.next()) is not None:
            used.add(target.id)
        return next((s for s in self._state.sets() if s.id == set_id and s.id not in used), None)

    # --- In the worker ---

    def prepare(self, set_id: int, step: int) -> None:
        """Make vectors for a while, then leave the rest to a new job."""
        deadline = _clock() + _JOB_SECONDS
        after: dict = {}
        while True:
            row = self._state.lock(shared=True)
            if row is None or (row.next_set_id, row.step) != (set_id, step):
                # Cancelled, or another delivery of this job went on already.
                self._session.rollback()
                return
            active, target = self._state.active(), self._state.next()
            kind, batch = self._next_batch(active, target, after)
            # No transaction stays open while the model answers.
            self._session.commit()
            if batch:
                self._prepare_batch(kind, target, batch, set_id, step)
                after[kind] = batch[-1][0]
            elif after:
                # Look for texts that were added meanwhile.
                after = {}
            elif self._switch(set_id, step):
                return
            if _clock() > deadline:
                row = self._state.lock()
                if (row.next_set_id, row.step) == (set_id, step):
                    self._enqueue_step(row, target)
                self._session.commit()
                return

    def _next_batch(self, active: VectorSet, target: VectorSet, after: dict) -> tuple:
        for kind in KINDS:
            batch = self._state.next_missing(kind, active, target, after.get(kind), _AT_ONCE)
            if batch:
                return kind, batch
        return None, []

    def _prepare_batch(self, kind, target: VectorSet, batch: list, set_id: int, step: int) -> None:
        with usage_context(None, "document.embed"):
            vectors = get_embedding_provider(target).embed([text for _, text in batch])
        row = self._state.lock(shared=True)
        if (row.next_set_id, row.step) == (set_id, step):
            by_chunk = {key: v for (key, _), v in zip(batch, vectors, strict=True)}
            self._state.save(kind, target, by_chunk)
        self._session.commit()

    def _switch(self, set_id: int, step: int) -> bool:
        """True when nothing is left to do. Saving vectors needs the same lock, so no text can
        be added with only the old model in between."""
        row = self._state.lock()
        if (row.next_set_id, row.step) != (set_id, step):
            self._session.rollback()
            return True
        active, target = self._state.active(), self._state.next()
        if self._next_batch(active, target, {})[1]:
            self._session.rollback()
            return False
        row.active_set_id = None if target.in_columns else target.id
        row.next_set_id = None
        row.step += 1
        self._session.commit()
        log.info("search now uses the embedding model %s instead of %s", target.model, active.model)
        return True

    def _enqueue_step(self, row, target: VectorSet) -> None:
        row.step += 1
        get_queue().enqueue_with(
            self._session, PREPARE_TASK, {"set_id": target.id, "step": row.step}
        )

    def delete_vectors(self, set_id: int) -> None:
        deadline = _clock() + _JOB_SECONDS
        while _clock() < deadline:
            # Somebody can start to use them again.
            self._state.lock(shared=True)
            vectors = self._unused(set_id)
            if vectors is None:
                self._session.rollback()
                return
            if not self._state.delete_some(vectors, _DELETED_AT_ONCE):
                self._state.remove(set_id)
                self._session.commit()
                return
            self._session.commit()
        get_queue().enqueue_with(self._session, DELETE_TASK, {"set_id": set_id})
        self._session.commit()


# Estimated tokens, estimated cost and the time that is left.
_NO = (None, None, None)
_clock = time.monotonic


def check_embedding_setup() -> None:
    check_model_settings(get_settings())
    with get_sessionmaker()() as session:
        EmbeddingStateService(session).check()
