"""Business logic for the two-stage ingestion pipeline.

Both stages are idempotent — Pub/Sub at-least-once delivery is handled by:
- `parse_and_chunk` row-locks the VSF and short-circuits if `pending_chunk_count`
  is already populated.
- `embed_chunks` skips already-embedded rows and only the final batch flips
  status to `completed`.
"""

import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from engine.ingestion.docling_pipeline import parse_and_chunk
from engine.models import Chunk
from engine.providers import get_embedding_provider
from engine.queues import get_queue
from engine.repositories import (
    ChunkRepository,
    FileRepository,
    VectorStoreFileRepository,
)
from engine.storage import get_file_storage

log = logging.getLogger(__name__)

EMBED_BATCH_SIZE = 100


class IngestionService:
    """Owns the engine-side ingestion pipeline. Construct one per task with a
    fresh session; the service commits at appropriate transaction boundaries."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._vsfs = VectorStoreFileRepository(session)
        self._files = FileRepository(session)
        self._chunks = ChunkRepository(session)
        self._storage = get_file_storage()
        self._embedding = get_embedding_provider()
        self._queue = get_queue()

    def parse_and_chunk_vsf(self, vsf_id: UUID) -> None:
        """Stage 1: Docling parse → persist chunks (no embeddings) → enqueue
        embed_batch_jobs for the new chunks."""
        vsf = self._vsfs.lock_by_id(vsf_id)
        if vsf is None:
            log.warning("ingest_job: vsf %s not found", vsf_id)
            return
        if vsf.pending_chunk_count is not None:
            log.info("ingest_job: vsf %s already ingested (idempotent skip)", vsf_id)
            return

        file_row = self._files.get_by_id(vsf.file_id)
        if file_row is None:
            self._vsfs.mark_failed(vsf_id, "source file not found")
            self._session.commit()
            return

        try:
            data = self._storage.get(file_row.storage_key)
            parsed = parse_and_chunk(
                filename=file_row.filename,
                data=data,
                chunking_strategy=vsf.chunking_strategy,
            )
        except Exception as e:  # noqa: BLE001
            log.exception("ingest_job: parse failed for vsf %s", vsf_id)
            self._vsfs.mark_failed(vsf_id, f"parse failed: {e}")
            self._session.commit()
            return

        if not parsed:
            self._vsfs.set_pending_chunk_count(vsf_id, 0)
            self._vsfs.mark_completed(vsf_id, datetime.now(timezone.utc))
            self._session.commit()
            return

        chunk_ids: list[UUID] = []
        for c in parsed:
            row = Chunk(
                workspace_id=vsf.workspace_id,
                vector_store_id=vsf.vector_store_id,
                vector_store_file_id=vsf.id,
                ordinal=c.ordinal,
                content=c.content,
                page_no=c.page_no,
                token_count=c.token_count,
            )
            chunk_ids.append(self._chunks.add_and_flush(row))

        self._vsfs.set_pending_chunk_count(vsf_id, len(chunk_ids))
        self._session.commit()

        # Fan out embed batches once the parse transaction is committed.
        for i in range(0, len(chunk_ids), EMBED_BATCH_SIZE):
            batch = chunk_ids[i : i + EMBED_BATCH_SIZE]
            self._queue.enqueue(
                "embed_batch_job",
                {"vsf_id": str(vsf_id), "chunk_ids": [str(c) for c in batch]},
            )

    def embed_chunks(self, vsf_id: UUID, chunk_ids: list[UUID]) -> None:
        """Stage N: embed up to EMBED_BATCH_SIZE chunks and update VSF progress."""
        rows = self._chunks.list_by_ids(chunk_ids)
        if not rows:
            return

        unembedded = [r for r in rows if r.embedding is None]
        if not unembedded:
            log.info("embed_batch_job: vsf %s batch already embedded", vsf_id)
            self._finish_batch(vsf_id, len(rows))
            return

        try:
            embeddings = self._embedding.embed([r.content for r in unembedded])
        except Exception as e:  # noqa: BLE001
            log.exception("embed_batch_job: embed call failed for vsf %s", vsf_id)
            self._vsfs.mark_failed(vsf_id, f"embed failed: {e}")
            self._session.commit()
            return

        for chunk_row, vec in zip(unembedded, embeddings, strict=True):
            chunk_row.embedding = vec
        self._session.flush()
        self._finish_batch(vsf_id, len(rows))

    def _finish_batch(self, vsf_id: UUID, n: int) -> None:
        remaining = self._vsfs.decrement_pending(vsf_id, n)
        if remaining <= 0:
            self._vsfs.mark_completed(vsf_id, datetime.now(timezone.utc))
        self._session.commit()
