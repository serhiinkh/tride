from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import Chunk, StoreFile


class ChunkRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, chunk: Chunk) -> None:
        self._s.add(chunk)

    def add_and_flush(self, chunk: Chunk) -> UUID:
        """Add a chunk and flush so the generated id is available immediately."""
        self._s.add(chunk)
        self._s.flush()
        return chunk.id

    def list_by_ids(self, chunk_ids: Iterable[UUID]) -> list[Chunk]:
        return list(
            self._s.execute(
                select(Chunk).where(Chunk.id.in_(list(chunk_ids))).order_by(Chunk.ordinal)
            ).scalars()
        )

    def list_by_file(
        self,
        project_id: UUID,
        file_id: UUID,
        store_id: UUID | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[Chunk]:
        stmt = (
            select(Chunk)
            .join(StoreFile, StoreFile.id == Chunk.store_file_id)
            .where(
                Chunk.project_id == project_id,
                StoreFile.file_id == file_id,
            )
            .order_by(Chunk.store_id, Chunk.ordinal)
            .limit(limit)
            .offset(offset)
        )
        if store_id is not None:
            stmt = stmt.where(Chunk.store_id == store_id)
        return list(self._s.execute(stmt).scalars())
