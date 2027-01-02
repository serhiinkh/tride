from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from engine.models import Chunk, File, StoreFile
from engine.vectors import VectorSet, has_vector, with_vectors

# Go on until enough passages of the project are found. Older versions of pgvector do not
# have this setting.
KEEP_SCANNING = text(
    "SELECT set_config('hnsw.iterative_scan', 'strict_order', true) FROM pg_extension "
    "WHERE extname = 'vector' AND string_to_array(extversion, '.')::int[] >= '{0,8}'"
)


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
        """Ordered text of one attachment for summarization, without its notes."""
        return list(
            self._s.execute(
                select(Chunk)
                .where(Chunk.store_file_id == store_file_id, Chunk.file_note_id.is_(None))
                .order_by(Chunk.ordinal)
                .limit(limit)
                .offset(offset)
            ).scalars()
        )

    def list_contents(self, store_file_id: UUID) -> list[str]:
        """Only the texts, in reading order and without notes. The embeddings of a long
        file are large."""
        return list(
            self._s.scalars(
                select(Chunk.content)
                .where(Chunk.store_file_id == store_file_id, Chunk.file_note_id.is_(None))
                .order_by(Chunk.ordinal)
            )
        )

    def list_texts(self, store_file_id: UUID) -> list[tuple[UUID, str]]:
        """In reading order and without notes."""
        rows = self._s.execute(
            select(Chunk.id, Chunk.content)
            .where(Chunk.store_file_id == store_file_id, Chunk.file_note_id.is_(None))
            .order_by(Chunk.ordinal)
        )
        return [(row[0], row[1]) for row in rows]

    def nearest(
        self, project_id: UUID, embedding: list[float], limit: int, vectors: VectorSet
    ) -> list[tuple[UUID, UUID, float]]:
        """Chunk, file and distance of the passages with the closest meaning, without notes."""
        query, column = with_vectors(
            select(Chunk.id, StoreFile.file_id)
            .join(StoreFile, StoreFile.id == Chunk.store_file_id)
            .join(File, File.id == StoreFile.file_id)
            .where(
                Chunk.project_id == project_id,
                Chunk.file_note_id.is_(None),
                StoreFile.status == "completed",
                File.archived_at.is_(None),
            ),
            Chunk,
            vectors,
        )
        distance = column.cosine_distance(embedding)
        self._s.execute(KEEP_SCANNING)
        rows = self._s.execute(query.add_columns(distance).order_by(distance).limit(limit))
        return [(row[0], row[1], float(row[2])) for row in rows]

    def list_notes(self, store_file_ids: Iterable[UUID]) -> list[Chunk]:
        """Chunks that hold notes, in the order they were added."""
        return list(
            self._s.scalars(
                select(Chunk)
                .where(
                    Chunk.store_file_id.in_(list(set(store_file_ids))),
                    Chunk.file_note_id.is_not(None),
                )
                .order_by(Chunk.ordinal)
            )
        )

    def next_ordinal(self, store_file_id: UUID) -> int:
        last = self._s.scalar(
            select(func.max(Chunk.ordinal)).where(Chunk.store_file_id == store_file_id)
        )
        return 0 if last is None else last + 1

    def list_by_ids(self, chunk_ids: Iterable[UUID]) -> list[Chunk]:
        return list(
            self._s.execute(
                select(Chunk).where(Chunk.id.in_(list(chunk_ids))).order_by(Chunk.ordinal)
            ).scalars()
        )

    def list_unembedded_ids(self, store_file_id: UUID, vectors: VectorSet) -> list[UUID]:
        return list(
            self._s.scalars(
                select(Chunk.id)
                .where(Chunk.store_file_id == store_file_id, ~has_vector(Chunk, vectors))
                .order_by(Chunk.id)
            )
        )

    def lock_unembedded_by_ids(
        self, store_file_id: UUID, chunk_ids: Iterable[UUID], vectors: VectorSet
    ) -> list[Chunk]:
        # A concurrent delivery waits here, then sees the committed embedding
        # and skips the row. Each chunk decrements pending work only once.
        return list(
            self._s.scalars(
                select(Chunk)
                .where(
                    Chunk.store_file_id == store_file_id,
                    Chunk.id.in_(list(chunk_ids)),
                    ~has_vector(Chunk, vectors),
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
            # Notes first, so a limit never cuts off what corrects the text.
            .order_by(Chunk.store_id, Chunk.file_note_id.is_(None), Chunk.ordinal)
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
                    # A note is not next to any text of the file.
                    or_(Chunk.id == anchor.id, Chunk.file_note_id.is_(None)),
                )
                .order_by(Chunk.ordinal)
            ).scalars()
        )
