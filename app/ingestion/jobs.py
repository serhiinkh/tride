"""Two-stage ingestion tasks.

Stage 1 (`ingest_job`): Docling parse + chunk + persist (no embeddings yet).
                        Idempotent — uses row lock + pending_chunk_count guard
                        to handle Pub/Sub at-least-once redelivery.

Stage N (`embed_batch_job`): embed up to 100 chunks per invocation. Last batch
                             flips status to `completed`.
"""

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select, update

from app.db import get_sessionmaker
from app.ingestion.docling_pipeline import parse_and_chunk
from app.models import Chunk, File, VectorStoreFile
from app.providers import get_embedding_provider
from app.queues import get_queue, register
from app.storage import get_file_storage

log = logging.getLogger(__name__)

_BATCH_SIZE = 100


@register("ingest_job")
def ingest_job(payload: dict[str, Any]) -> None:
    vsf_id = UUID(payload["vsf_id"])
    Session = get_sessionmaker()

    with Session() as session:
        # row lock + idempotency guard
        vsf = session.execute(
            select(VectorStoreFile).where(VectorStoreFile.id == vsf_id).with_for_update()
        ).scalar_one_or_none()
        if vsf is None:
            log.warning("ingest_job: vsf %s not found", vsf_id)
            return
        if vsf.pending_chunk_count is not None:
            log.info("ingest_job: vsf %s already ingested (idempotent skip)", vsf_id)
            return

        file_row = session.get(File, vsf.file_id)
        if file_row is None:
            _fail(session, vsf, "source file not found")
            return

        try:
            data = get_file_storage().get(file_row.storage_key)
            chunks = parse_and_chunk(
                filename=file_row.filename,
                data=data,
                chunking_strategy=vsf.chunking_strategy,
            )
        except Exception as e:  # noqa: BLE001
            log.exception("ingest_job: parse failed for vsf %s", vsf_id)
            _fail(session, vsf, f"parse failed: {e}")
            return

        if not chunks:
            vsf.pending_chunk_count = 0
            vsf.status = "completed"
            vsf.completed_at = datetime.now(timezone.utc)
            session.commit()
            return

        chunk_ids: list[UUID] = []
        for c in chunks:
            row = Chunk(
                workspace_id=vsf.workspace_id,
                vector_store_id=vsf.vector_store_id,
                vector_store_file_id=vsf.id,
                ordinal=c.ordinal,
                content=c.content,
                page_no=c.page_no,
                token_count=c.token_count,
            )
            session.add(row)
            session.flush()
            chunk_ids.append(row.id)

        vsf.pending_chunk_count = len(chunk_ids)
        session.commit()

    # enqueue embed batches outside the DB transaction
    queue = get_queue()
    for i in range(0, len(chunk_ids), _BATCH_SIZE):
        batch = chunk_ids[i : i + _BATCH_SIZE]
        queue.enqueue(
            "embed_batch_job",
            {"vsf_id": str(vsf_id), "chunk_ids": [str(c) for c in batch]},
        )


@register("embed_batch_job")
def embed_batch_job(payload: dict[str, Any]) -> None:
    vsf_id = UUID(payload["vsf_id"])
    chunk_ids = [UUID(c) for c in payload["chunk_ids"]]
    Session = get_sessionmaker()

    with Session() as session:
        rows = session.execute(
            select(Chunk).where(Chunk.id.in_(chunk_ids)).order_by(Chunk.ordinal)
        ).scalars().all()
        if not rows:
            return

        # idempotency: if all already embedded, just decrement and exit
        unembedded = [r for r in rows if r.embedding is None]
        if not unembedded:
            log.info("embed_batch_job: vsf %s batch already embedded", vsf_id)
            _decrement_pending(session, vsf_id, len(rows))
            return

        try:
            embeddings = get_embedding_provider().embed([r.content for r in unembedded])
        except Exception as e:  # noqa: BLE001
            log.exception("embed_batch_job: embed call failed for vsf %s", vsf_id)
            session.execute(
                update(VectorStoreFile)
                .where(VectorStoreFile.id == vsf_id)
                .values(status="failed", error=f"embed failed: {e}")
            )
            session.commit()
            return

        for chunk_row, vec in zip(unembedded, embeddings, strict=True):
            chunk_row.embedding = vec
        session.flush()

        _decrement_pending(session, vsf_id, len(rows))


def _decrement_pending(session, vsf_id: UUID, n: int) -> None:
    remaining = session.execute(
        update(VectorStoreFile)
        .where(VectorStoreFile.id == vsf_id)
        .values(pending_chunk_count=VectorStoreFile.pending_chunk_count - n)
        .returning(VectorStoreFile.pending_chunk_count)
    ).scalar_one()
    if remaining <= 0:
        session.execute(
            update(VectorStoreFile)
            .where(VectorStoreFile.id == vsf_id, VectorStoreFile.status != "failed")
            .values(status="completed", completed_at=datetime.now(timezone.utc))
        )
    session.commit()


def _fail(session, vsf: VectorStoreFile, msg: str) -> None:
    vsf.status = "failed"
    vsf.error = msg
    session.commit()
