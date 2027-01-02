from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import Integer, and_, delete, func, or_, select, text, update
from sqlalchemy import cast as sql_cast
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.models import Chunk, EmbeddingSet, EmbeddingState
from engine.vectors import KINDS, TABLES, ChunkKind, VectorSet, has_vector, with_vectors


class EmbeddingModelChangedError(RuntimeError):
    """Search changed to another model meanwhile. The job is tried again with that one."""


class EmbeddingStateRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def is_available(self) -> bool:
        """False until the migration that adds the tables has run."""
        return self._s.execute(select(func.to_regclass("embedding_sets"))).scalar() is not None

    def vector_size(self) -> int | None:
        """Size of the `chunks.embedding` column, or None before the first migration."""
        return self._s.execute(
            text(
                "SELECT atttypmod FROM pg_attribute "
                "WHERE attrelid = to_regclass('chunks') AND attname = 'embedding'"
            )
        ).scalar()

    # --- The sets ---

    def active(self) -> VectorSet:
        """The set that search uses. Asked every time, because it can change while Tride runs."""
        row = self._s.scalar(
            select(EmbeddingSet)
            .join(
                EmbeddingState,
                or_(
                    EmbeddingState.active_set_id == EmbeddingSet.id,
                    and_(EmbeddingState.active_set_id.is_(None), EmbeddingSet.in_columns),
                ),
            )
            .execution_options(populate_existing=True)
        )
        if row is not None:
            return _vector_set(row)
        size = self.vector_size()
        if size is None:
            raise RuntimeError("The database has no tables yet. Run the database migrations.")
        return VectorSet(id=0, model="", size=size, in_columns=True)

    def next(self) -> VectorSet | None:
        row = self._s.scalar(
            select(EmbeddingSet)
            .join(EmbeddingState, EmbeddingState.next_set_id == EmbeddingSet.id)
            .execution_options(populate_existing=True)
        )
        return _vector_set(row) if row else None

    def sets(self) -> list[VectorSet]:
        rows = self._s.scalars(
            select(EmbeddingSet).order_by(EmbeddingSet.id).execution_options(populate_existing=True)
        )
        return [_vector_set(row) for row in rows]

    def add(self, model: str, provider: str | None, size: int) -> VectorSet:
        row = EmbeddingSet(model=model, provider=provider, size=size, in_columns=False)
        self._s.add(row)
        self._s.flush()
        return _vector_set(row)

    def rename(self, set_id: int, model: str, provider: str | None) -> None:
        self._s.execute(
            update(EmbeddingSet)
            .where(EmbeddingSet.id == set_id)
            .values(model=model, provider=provider)
        )

    def remove(self, set_id: int) -> None:
        self._s.execute(
            delete(EmbeddingSet).where(EmbeddingSet.id == set_id, ~EmbeddingSet.in_columns)
        )

    # --- The state ---

    def recorded_model(self) -> str | None:
        """The model of the vectors in the columns."""
        return self._s.execute(select(EmbeddingState.model)).scalar_one_or_none()

    def record_if_missing(self, model: str) -> None:
        """The API and the worker may start together, so the first one wins."""
        self._s.execute(insert(EmbeddingState).values(id=1, model=model).on_conflict_do_nothing())
        # An older version may have changed the name since the last start.
        self._s.execute(
            insert(EmbeddingSet)
            .from_select(
                ["model", "size", "in_columns"],
                select(
                    EmbeddingState.model,
                    sql_cast(self.vector_size(), Integer),
                    text("true"),
                ),
            )
            .on_conflict_do_update(
                index_elements=[EmbeddingSet.in_columns],
                index_where=EmbeddingSet.in_columns,
                set_={"model": select(EmbeddingState.model).scalar_subquery(), "provider": None},
                where=EmbeddingSet.model != select(EmbeddingState.model).scalar_subquery(),
            )
        )

    def name_columns(self, model: str, provider: str | None) -> None:
        self._s.execute(update(EmbeddingState).values(model=model, recorded_at=func.now()))
        self._s.execute(
            update(EmbeddingSet)
            .where(EmbeddingSet.in_columns)
            .values(model=model, provider=provider)
        )

    def state(self) -> EmbeddingState | None:
        return self._s.scalar(select(EmbeddingState).execution_options(populate_existing=True))

    def lock(self, *, shared: bool = False) -> EmbeddingState | None:
        """Shared for saving vectors, alone for a change of the sets."""
        return self._s.scalar(
            select(EmbeddingState)
            .with_for_update(read=shared)
            .execution_options(populate_existing=True)
        )

    def hold(self, vectors: VectorSet) -> None:
        """Keep search on this set until the commit, so what is saved now can be found."""
        self.lock(shared=True)
        if self.active().id != vectors.id:
            raise EmbeddingModelChangedError("The embedding model changed meanwhile.")

    # --- The vectors ---

    def has_vectors(self, vectors: VectorSet) -> bool:
        return any(
            self._s.scalar(select(kind.id).where(has_vector(kind, vectors)).limit(1)) is not None
            for kind in KINDS
        )

    def count(self, vectors: VectorSet) -> int:
        return sum(
            self._s.scalar(
                select(func.count()).select_from(kind).where(has_vector(kind, vectors))
                if vectors.in_columns
                else select(func.count())
                .select_from(TABLES[kind])
                .where(TABLES[kind].set_id == vectors.id)
            )
            or 0
            for kind in KINDS
        )

    def missing(self, active: VectorSet, target: VectorSet) -> tuple[int, int]:
        """How many texts search finds now and the target lacks, and about how many tokens."""
        texts = tokens = 0
        for kind in KINDS:
            # Most languages need about one token for four characters.
            size = func.length(kind.content) / 4
            if kind is Chunk:
                size = func.coalesce(Chunk.token_count, size)
            row = self._s.execute(
                select(func.count(), func.coalesce(func.sum(size), 0))
                .select_from(kind)
                .where(has_vector(kind, active), ~has_vector(kind, target))
            ).one()
            texts += row[0]
            tokens += int(row[1])
        return texts, tokens

    def next_missing(
        self, kind: ChunkKind, active: VectorSet, target: VectorSet, after: UUID | None, limit: int
    ) -> list[tuple[UUID, str]]:
        query = (
            select(kind.id, kind.content)
            .where(has_vector(kind, active), ~has_vector(kind, target))
            .order_by(kind.id)
            .limit(limit)
        )
        if after is not None:
            query = query.where(kind.id > after)
        return [(row[0], row[1]) for row in self._s.execute(query)]

    def read(
        self, kind: ChunkKind, vectors: VectorSet, chunk_ids: Iterable[UUID]
    ) -> dict[UUID, list[float]]:
        query, column = with_vectors(select(kind.id), kind, vectors)
        rows = self._s.execute(query.add_columns(column).where(kind.id.in_(list(chunk_ids))))
        return {row[0]: row[1] for row in rows}

    def save(self, kind: ChunkKind, vectors: VectorSet, by_chunk: dict[UUID, list[float]]) -> None:
        """Leaves out chunks that were deleted meanwhile."""
        existing = self._s.scalars(
            select(kind.id)
            .where(kind.id.in_(list(by_chunk)))
            .order_by(kind.id)
            .with_for_update(read=True, key_share=True)
        ).all()
        if not existing:
            return
        if vectors.in_columns:
            self._s.execute(
                update(kind), [{"id": key, "embedding": by_chunk[key]} for key in existing]
            )
            return
        self._s.execute(
            insert(TABLES[kind]).on_conflict_do_nothing(),
            [
                {"set_id": vectors.id, "chunk_id": key, "embedding": by_chunk[key]}
                for key in existing
            ],
        )

    def delete_some(self, vectors: VectorSet, limit: int) -> int:
        """Delete up to `limit` vectors and return how many."""
        for kind in KINDS:
            if vectors.in_columns:
                some = select(kind.id).where(kind.embedding.is_not(None)).limit(limit)
                statement = update(kind).where(kind.id.in_(some)).values(embedding=None)
            else:
                table = TABLES[kind]
                some = select(table.chunk_id).where(table.set_id == vectors.id).limit(limit)
                statement = delete(table).where(
                    table.set_id == vectors.id, table.chunk_id.in_(some)
                )
            done = self._s.execute(
                statement, execution_options={"synchronize_session": False}
            ).rowcount
            if done:
                return done
        return 0


def _vector_set(row: EmbeddingSet) -> VectorSet:
    return VectorSet(
        id=row.id,
        model=row.model,
        size=row.size,
        provider=row.provider,
        in_columns=row.in_columns,
    )
