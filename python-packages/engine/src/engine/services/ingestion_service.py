"""Business logic for the two-stage ingestion pipeline.

Both stages are idempotent — Pub/Sub at-least-once delivery is handled by:
- `parse_and_chunk_store_file` row-locks the StoreFile and short-circuits if
  `pending_chunk_count` is already populated.
- `embed_chunks` skips already-embedded rows and only the final batch flips
  status to `completed`.
"""

import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.ingestion.docling_pipeline import (
    DocumentTooLargeError,
    parse_and_chunk,
)
from engine.models import Chunk
from engine.providers import get_embedding_provider
from engine.queues import get_queue
from engine.repositories import (
    ChunkRepository,
    FileRepository,
    StoreFileRepository,
)
from engine.storage import get_file_storage

log = logging.getLogger(__name__)

EMBED_BATCH_SIZE = 100


class IngestionService:
    """Owns the engine-side ingestion pipeline. Construct one per task with a
    fresh session; the service commits at appropriate transaction boundaries."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._store_files = StoreFileRepository(session)
        self._files = FileRepository(session)
        self._chunks = ChunkRepository(session)
        self._storage = get_file_storage()
        self._embedding = get_embedding_provider()
        self._queue = get_queue()

    def parse_and_chunk_store_file(self, store_file_id: UUID) -> None:
        """Stage 1: Docling parse → persist chunks (no embeddings) → enqueue
        embed_batch_jobs for the new chunks."""
        sf = self._store_files.lock_by_id(store_file_id)
        if sf is None:
            log.warning("ingest_job: store_file %s not found", store_file_id)
            return
        if sf.pending_chunk_count is not None:
            log.info(
                "ingest_job: store_file %s already ingested (idempotent skip)",
                store_file_id,
            )
            return

        file_row = self._files.get_by_id(sf.file_id)
        if file_row is None:
            self._store_files.mark_failed(store_file_id, "source file not found")
            self._session.commit()
            return

        try:
            parse_url = get_settings().parse_service_url
            if parse_url:
                from engine.ingestion.parse_client import parse_and_chunk_remote  # lazy: cloud-only

                parsed = parse_and_chunk_remote(
                    storage_key=file_row.storage_key,
                    filename=file_row.filename,
                    chunking_strategy=sf.chunking_strategy,
                    service_url=parse_url,
                )
            else:
                data = self._storage.get(file_row.storage_key)
                parsed = parse_and_chunk(
                    filename=file_row.filename,
                    data=data,
                    chunking_strategy=sf.chunking_strategy,
                )
        except DocumentTooLargeError as e:
            # Expected denial — log a short warning, no traceback.
            log.warning(
                "ingest_job: document too large for store_file %s (%d words, limit %d)",
                store_file_id,
                e.word_count,
                e.limit,
            )
            self._store_files.mark_failed(store_file_id, str(e))
            self._session.commit()
            return
        except Exception as e:  # noqa: BLE001
            log.exception("ingest_job: parse failed for store_file %s", store_file_id)
            self._store_files.mark_failed(store_file_id, f"parse failed: {e}")
            self._session.commit()
            return

        if not parsed:
            self._store_files.set_pending_chunk_count(store_file_id, 0)
            self._store_files.mark_completed(store_file_id, datetime.now(timezone.utc))
            self._session.commit()
            return

        chunk_ids: list[UUID] = []
        for c in parsed:
            row = Chunk(
                project_id=sf.project_id,
                store_id=sf.store_id,
                store_file_id=sf.id,
                ordinal=c.ordinal,
                content=c.content,
                page_no=c.page_no,
                token_count=c.token_count,
            )
            chunk_ids.append(self._chunks.add_and_flush(row))

        self._store_files.set_pending_chunk_count(store_file_id, len(chunk_ids))
        self._session.commit()

        # Fan out embed batches once the parse transaction is committed.
        for i in range(0, len(chunk_ids), EMBED_BATCH_SIZE):
            batch = chunk_ids[i : i + EMBED_BATCH_SIZE]
            self._queue.enqueue(
                "embed_batch_job",
                {
                    "store_file_id": str(store_file_id),
                    "chunk_ids": [str(c) for c in batch],
                },
            )

    def embed_chunks(self, store_file_id: UUID, chunk_ids: list[UUID]) -> None:
        """Stage N: embed up to EMBED_BATCH_SIZE chunks and update progress."""
        rows = self._chunks.list_by_ids(chunk_ids)
        if not rows:
            return

        unembedded = [r for r in rows if r.embedding is None]
        if not unembedded:
            log.info("embed_batch_job: store_file %s batch already embedded", store_file_id)
            self._finish_batch(store_file_id, len(rows))
            return

        try:
            embeddings = self._embedding.embed([r.content for r in unembedded])
        except Exception as e:  # noqa: BLE001
            log.exception("embed_batch_job: embed call failed for store_file %s", store_file_id)
            self._store_files.mark_failed(store_file_id, f"embed failed: {e}")
            self._session.commit()
            return

        for chunk_row, vec in zip(unembedded, embeddings, strict=True):
            chunk_row.embedding = vec
        self._session.flush()
        self._finish_batch(store_file_id, len(rows))

    def _finish_batch(self, store_file_id: UUID, n: int) -> None:
        remaining = self._store_files.decrement_pending(store_file_id, n)
        just_completed = remaining <= 0
        if just_completed:
            self._store_files.mark_completed(store_file_id, datetime.now(timezone.utc))
        self._session.commit()
        # Fire summarization once, on the batch that finishes ingestion.
        # Idempotent on the worker side (handler skips if already
        # summarized), so a duplicate Pub/Sub redelivery is harmless.
        if just_completed:
            self._queue.enqueue("summarize_job", {"store_file_id": str(store_file_id)})
