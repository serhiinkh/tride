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
from engine.file_notes import note_text
from engine.ingestion.docling_pipeline import PLAIN_TEXT_EXTENSIONS, DocumentTooLargeError
from engine.ingestion.parse_client import parse_and_chunk_remote
from engine.models import Chunk
from engine.providers import get_embedding_provider
from engine.providers.usage_context import usage_context
from engine.vectors import VectorSet
from engine.queues import get_queue
from engine.repositories import (
    ChunkRepository,
    EmbeddingStateRepository,
    FileNoteRepository,
    FileRepository,
    JobRepository,
    StoreFileRepository,
)

log = logging.getLogger(__name__)

EMBED_BATCH_SIZE = 100
NO_TEXT_ERROR = "No readable text was found in this file, so it will not appear in search."


def _needs_text(filename: str) -> bool:
    """An empty note is fine. A PDF or photo without text would silently be missing."""
    return Path(filename).suffix.lower() not in PLAIN_TEXT_EXTENSIONS


class IngestionService:
    """Owns the engine-side ingestion pipeline. Construct one per task with a
    fresh session; the service commits at appropriate transaction boundaries."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._store_files = StoreFileRepository(session)
        self._files = FileRepository(session)
        self._chunks = ChunkRepository(session)
        self._notes = FileNoteRepository(session)
        self._vectors = EmbeddingStateRepository(session)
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
            # A note is text that search can find, for example on a photo.
            notes = self._notes.list_by_files(sf.project_id, [sf.file_id])
            if not notes and _needs_text(file_row.filename):
                # An empty note is fine. A PDF or slide deck without text is not:
                # search would silently miss it.
                self._store_files.mark_failed(store_file_id, NO_TEXT_ERROR)
                self._session.commit()
                return
            self._store_files.set_pending_chunk_count(store_file_id, 0)
            self._store_files.mark_completed(store_file_id, datetime.now(timezone.utc))
            if notes:
                self._enqueue("index_file_notes_job", file_id=sf.file_id)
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
        # In the same commit, because the next try would skip a file that has its count.
        self._enqueue_embedding_batches(store_file_id, chunk_ids)
        if self._notes.list_by_files(sf.project_id, [sf.file_id]):
            self._enqueue("index_file_notes_job", file_id=sf.file_id)
        self._session.commit()

    def index_file_notes(self, file_id: UUID) -> None:
        """Make every note on the file searchable. Safe to run again.

        Runs after a note was added and after the file was processed again. It is kept
        apart from the file's own progress, so a failure never marks the file as failed."""
        file_row = self._files.get_by_id(file_id)
        if file_row is None:
            return
        # Oldest first, so the ordinals follow the order they were added.
        notes = self._notes.list_by_files(file_row.project_id, [file_id])[::-1]
        # Waits for a running parse, which holds the same lock.
        locked = self._store_files.lock_by_file(file_row.project_id, file_id)
        for row in locked if notes else []:
            if row.status == "failed" and row.error == NO_TEXT_ERROR:
                # Now it has text that search can find.
                row.status, row.error = "completed", None
                row.pending_chunk_count, row.completed_at = 0, datetime.now(timezone.utc)
        for row in locked if not notes and _needs_text(file_row.filename) else []:
            if row.status == "completed" and not self._chunks.count_by_store_file(row.id):
                # Its last note was removed, so search misses the file again.
                self._store_files.mark_failed(row.id, NO_TEXT_ERROR)
        # Without a count the parse has not run yet and will start this job itself.
        store_files = [row for row in locked if row.pending_chunk_count is not None]
        saved = self._chunks.list_notes([row.id for row in store_files])
        used = self._vectors.active()
        ready = self._vectors.read(Chunk, used, [chunk.id for chunk in saved])
        waiting = [chunk for chunk in saved if chunk.id not in ready]
        known = {(chunk.store_file_id, chunk.file_note_id) for chunk in saved}
        for row in store_files:
            for note in notes:
                if (row.id, note.id) in known:
                    continue
                chunk = Chunk(
                    project_id=row.project_id,
                    store_id=row.store_id,
                    store_file_id=row.id,
                    ordinal=self._chunks.next_ordinal(row.id),
                    content=note_text(
                        note, filename=file_row.filename, file_sha256=file_row.sha256
                    ),
                    file_note_id=note.id,
                )
                self._chunks.add_and_flush(chunk)
                waiting.append(chunk)
        # Word search finds them from here on, also if the next step fails.
        self._session.commit()
        if not waiting:
            return
        with usage_context(file_row.project_id, "document.embed"):
            embeddings = get_embedding_provider(used).embed([chunk.content for chunk in waiting])
        self._save_vectors(used, waiting, embeddings)
        self._session.commit()

    def _save_vectors(
        self, used: VectorSet, chunks: list[Chunk], embeddings: list[list[float]]
    ) -> None:
        self._vectors.hold(used)
        by_chunk = {chunk.id: v for chunk, v in zip(chunks, embeddings, strict=True)}
        self._vectors.save(Chunk, used, by_chunk)

    def _enqueue(self, task: str, **ids: UUID) -> None:
        """Part of the next commit."""
        payload = {name: str(value) for name, value in ids.items()}
        self._queue.enqueue_with(self._session, task, payload)

    def _enqueue_embedding_batches(self, store_file_id: UUID, chunk_ids: list[UUID]) -> None:
        for offset in range(0, len(chunk_ids), EMBED_BATCH_SIZE):
            batch = chunk_ids[offset : offset + EMBED_BATCH_SIZE]
            self._queue.enqueue_with(
                self._session,
                "embed_batch_job",
                {
                    "store_file_id": str(store_file_id),
                    "chunk_ids": [str(value) for value in batch],
                },
            )

    def retry_store_file(self, store_file_id: UUID) -> None:
        """Resume an explicitly requested retry, preserving finished chunks."""
        sf = self._store_files.lock_by_id(store_file_id)
        if sf is None or sf.status != "in_progress":
            return
        # They would only repeat what starts over now.
        JobRepository(self._session).forget_failed_file(store_file_id)
        if sf.pending_chunk_count is None:
            self._session.commit()
            self.parse_and_chunk_store_file(store_file_id)
            return
        chunk_ids = self._chunks.list_unembedded_ids(store_file_id, self._vectors.active())
        self._store_files.set_pending_chunk_count(store_file_id, len(chunk_ids))
        if not chunk_ids:
            self._store_files.mark_completed(store_file_id, datetime.now(timezone.utc))
            self._enqueue("summarize_job", store_file_id=store_file_id)
        self._enqueue_embedding_batches(store_file_id, chunk_ids)
        self._session.commit()

    def embed_chunks(self, store_file_id: UUID, chunk_ids: list[UUID]) -> None:
        """Stage N: embed up to EMBED_BATCH_SIZE chunks and update progress."""
        used = self._vectors.active()
        unembedded = self._chunks.lock_unembedded_by_ids(store_file_id, chunk_ids, used)
        if not unembedded:
            log.info("embed_batch_job: store_file %s batch already embedded", store_file_id)
            return

        try:
            with usage_context(unembedded[0].project_id, "document.embed"):
                embeddings = get_embedding_provider(used).embed([r.content for r in unembedded])
        except Exception as e:  # noqa: BLE001
            log.exception("embed_batch_job: embed call failed for store_file %s", store_file_id)
            self._store_files.mark_failed(store_file_id, f"embed failed: {e}")
            self._session.commit()
            return

        self._save_vectors(used, unembedded, embeddings)
        self._finish_batch(store_file_id, len(unembedded))

    def _finish_batch(self, store_file_id: UUID, n: int) -> None:
        remaining = self._store_files.decrement_pending(store_file_id, n)
        if remaining == 0:
            self._store_files.mark_completed(store_file_id, datetime.now(timezone.utc))
            # Once, on the batch that finishes the file. The handler skips a file that has
            # its summary, so a second delivery is harmless.
            self._enqueue("summarize_job", store_file_id=store_file_id)
        self._session.commit()
