from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.models import Chunk, EmbeddingState, TicketChunk


class EmbeddingStateRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def is_available(self) -> bool:
        """False until the migration that adds the table has run."""
        return self._s.execute(select(func.to_regclass("embedding_state"))).scalar() is not None

    def vector_size(self) -> int | None:
        """Size of the `chunks.embedding` column, or None before the first migration."""
        return self._s.execute(
            text(
                "SELECT atttypmod FROM pg_attribute "
                "WHERE attrelid = to_regclass('chunks') AND attname = 'embedding'"
            )
        ).scalar()

    def has_vectors(self) -> bool:
        of_files = select(Chunk.id).where(Chunk.embedding.is_not(None)).exists()
        return self._s.execute(select(or_(of_files, select(TicketChunk.id).exists()))).scalar_one()

    def recorded_model(self) -> str | None:
        return self._s.execute(select(EmbeddingState.model)).scalar_one_or_none()

    def record_if_missing(self, model: str) -> None:
        """The API and the worker may start together, so the first one wins."""
        self._s.execute(insert(EmbeddingState).values(id=1, model=model).on_conflict_do_nothing())

    def replace_model(self, model: str) -> None:
        values = {"model": model, "recorded_at": func.now()}
        self._s.execute(
            insert(EmbeddingState)
            .values(id=1, **values)
            .on_conflict_do_update(index_elements=[EmbeddingState.id], set_=values)
        )
