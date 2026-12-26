from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.models import Chunk, File, StoreFile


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

    def list_by_store_file(
        self, store_file_id: UUID, limit: int = 200, offset: int = 0
    ) -> list[Chunk]:
        """Ordered chunk listing for one attachment. Used by summarization
        + the agent's `get_file_chunks` tool."""
        return list(
            self._s.execute(
                select(Chunk)
                .where(Chunk.store_file_id == store_file_id)
                .order_by(Chunk.ordinal)
                .limit(limit)
                .offset(offset)
            ).scalars()
        )

    def list_contents(self, store_file_id: UUID) -> list[str]:
        """Only the texts, in reading order. The embeddings of a long file are large."""
        return list(
            self._s.scalars(
                select(Chunk.content)
                .where(Chunk.store_file_id == store_file_id)
                .order_by(Chunk.ordinal)
            )
        )

    def list_by_ids(self, chunk_ids: Iterable[UUID]) -> list[Chunk]:
        return list(
            self._s.execute(
                select(Chunk).where(Chunk.id.in_(list(chunk_ids))).order_by(Chunk.ordinal)
            ).scalars()
        )

    def list_unembedded_ids(self, store_file_id: UUID) -> list[UUID]:
        return list(
            self._s.scalars(
                select(Chunk.id)
                .where(Chunk.store_file_id == store_file_id, Chunk.embedding.is_(None))
                .order_by(Chunk.id)
            )
        )

    def lock_unembedded_by_ids(self, store_file_id: UUID, chunk_ids: Iterable[UUID]) -> list[Chunk]:
        # A concurrent delivery waits here, then sees the committed embedding
        # and skips the row. Each chunk decrements pending work only once.
        return list(
            self._s.scalars(
                select(Chunk)
                .where(
                    Chunk.store_file_id == store_file_id,
                    Chunk.id.in_(list(chunk_ids)),
                    Chunk.embedding.is_(None),
                )
                .order_by(Chunk.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    def list_by_file(
        self,
        project_id: UUID,
        file_id: UUID,
        store_id: UUID | None = None,
        limit: int = 200,
        offset: int = 0,
        active_only: bool = False,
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
        if active_only:
            stmt = stmt.join(File, File.id == StoreFile.file_id).where(File.archived_at.is_(None))
        return list(self._s.execute(stmt).scalars())

    def count_by_store_file(self, store_file_id: UUID) -> int:
        return int(
            self._s.execute(
                select(func.count()).select_from(Chunk).where(Chunk.store_file_id == store_file_id)
            ).scalar_one()
        )

    def find_around(
        self,
        project_id: UUID,
        chunk_id: UUID,
        window: int,
        *,
        active_only: bool = False,
    ) -> list[Chunk]:
        """Return the chunk identified by `chunk_id` together with its
        neighbours (`±window` ordinals) from the same StoreFile, ordered by
        ordinal. Used to render a citation in context.

        Returns an empty list if the chunk doesn't exist or doesn't belong
        to the project. Anchor + neighbours come from the same StoreFile so
        we don't mix chunks from a re-ingested attachment.
        """
        anchor_stmt = select(Chunk).where(Chunk.id == chunk_id, Chunk.project_id == project_id)
        if active_only:
            anchor_stmt = (
                anchor_stmt.join(StoreFile, StoreFile.id == Chunk.store_file_id)
                .join(File, File.id == StoreFile.file_id)
                .where(File.archived_at.is_(None))
            )
        anchor = self._s.execute(anchor_stmt).scalar_one_or_none()
        if anchor is None:
            return []
        return list(
            self._s.execute(
                select(Chunk)
                .where(
                    Chunk.store_file_id == anchor.store_file_id,
                    Chunk.ordinal >= anchor.ordinal - window,
                    Chunk.ordinal <= anchor.ordinal + window,
                )
                .order_by(Chunk.ordinal)
            ).scalars()
        )
