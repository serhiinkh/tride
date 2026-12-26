"""Business logic for the two-stage ingestion pipeline.

Both stages are idempotent — Pub/Sub at-least-once delivery is handled by:
- `parse_and_chunk_store_file` row-locks the StoreFile and short-circuits if
  `pending_chunk_count` is already populated.
- `embed_chunks` skips already-embedded rows and only the final batch flips
  status to `completed`.
"""

import logging
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.ingestion.docling_pipeline import PLAIN_TEXT_EXTENSIONS, DocumentTooLargeError
from engine.ingestion.parse_client import parse_and_chunk_remote
from engine.models import Chunk
from engine.providers import get_embedding_provider
from engine.providers.usage_context import usage_context
from engine.queues import get_queue
from engine.repositories import (
    ChunkRepository,
    FileRepository,
    StoreFileRepository,
)

log = logging.getLogger(__name__)

EMBED_BATCH_SIZE = 100
NO_TEXT_ERROR = "No readable text was found in this file, so it will not appear in search."


class IngestionService:
    """Owns the engine-side ingestion pipeline. Construct one per task with a
    fresh session; the service commits at appropriate transaction boundaries."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._store_files = StoreFileRepository(session)
        self._files = FileRepository(session)
        self._chunks = ChunkRepository(session)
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

        parse_url = get_settings().parse_service_url
        if not parse_url:
            self._store_files.mark_failed(store_file_id, "PARSE_SERVICE_URL must be set")
            self._session.commit()
            return

        try:
            parsed = parse_and_chunk_remote(
                storage_key=file_row.storage_key,
                filename=file_row.filename,
                chunking_strategy=sf.chunking_strategy,
                service_url=parse_url,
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
            if Path(file_row.filename).suffix.lower() not in PLAIN_TEXT_EXTENSIONS:
                # An empty note is fine. A PDF or slide deck without text is not:
                # search would silently miss it.
                self._store_files.mark_failed(store_file_id, NO_TEXT_ERROR)
                self._session.commit()
                return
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

        self._enqueue_embedding_batches(store_file_id, chunk_ids)

    def _enqueue_embedding_batches(self, store_file_id: UUID, chunk_ids: list[UUID]) -> None:
        try:
            for offset in range(0, len(chunk_ids), EMBED_BATCH_SIZE):
                self._queue.enqueue(
                    "embed_batch_job",
                    {
                        "store_file_id": str(store_file_id),
                        "chunk_ids": [
                            str(value) for value in chunk_ids[offset : offset + EMBED_BATCH_SIZE]
                        ],
                    },
                )
        except Exception:  # noqa: BLE001
            log.exception("embedding batches could not be queued for %s", store_file_id)
            self._store_files.mark_failed(
                store_file_id, "queue failed: indexing could not be scheduled"
            )
            self._session.commit()

    def retry_store_file(self, store_file_id: UUID) -> None:
        """Resume an explicitly requested retry, preserving finished chunks."""
        sf = self._store_files.lock_by_id(store_file_id)
        if sf is None or sf.status != "in_progress":
            return
        if sf.pending_chunk_count is None:
            self._session.commit()
            self.parse_and_chunk_store_file(store_file_id)
            return
        chunk_ids = self._chunks.list_unembedded_ids(store_file_id)
        self._store_files.set_pending_chunk_count(store_file_id, len(chunk_ids))
        if not chunk_ids:
            self._store_files.mark_completed(store_file_id, datetime.now(timezone.utc))
        self._session.commit()
        if not chunk_ids:
            self._queue.enqueue("summarize_job", {"store_file_id": str(store_file_id)})
        self._enqueue_embedding_batches(store_file_id, chunk_ids)

    def embed_chunks(self, store_file_id: UUID, chunk_ids: list[UUID]) -> None:
        """Stage N: embed up to EMBED_BATCH_SIZE chunks and update progress."""
        unembedded = self._chunks.lock_unembedded_by_ids(store_file_id, chunk_ids)
        if not unembedded:
            log.info("embed_batch_job: store_file %s batch already embedded", store_file_id)
            return

        try:
            with usage_context(unembedded[0].project_id, "document.embed"):
                embeddings = self._embedding.embed([r.content for r in unembedded])
        except Exception as e:  # noqa: BLE001
            log.exception("embed_batch_job: embed call failed for store_file %s", store_file_id)
            self._store_files.mark_failed(store_file_id, f"embed failed: {e}")
            self._session.commit()
            return

        for chunk_row, vec in zip(unembedded, embeddings, strict=True):
            chunk_row.embedding = vec
        self._session.flush()
        self._finish_batch(store_file_id, len(unembedded))

    def _finish_batch(self, store_file_id: UUID, n: int) -> None:
        remaining = self._store_files.decrement_pending(store_file_id, n)
        just_completed = remaining == 0
        if just_completed:
            self._store_files.mark_completed(store_file_id, datetime.now(timezone.utc))
        self._session.commit()
        # Fire summarization once, on the batch that finishes ingestion.
        # Idempotent on the worker side (handler skips if already
        # summarized), so a duplicate Pub/Sub redelivery is harmless.
        if just_completed:
            self._queue.enqueue("summarize_job", {"store_file_id": str(store_file_id)})
