"""Queue handlers for the two-stage ingestion pipeline.

These are thin shims: each handler opens a session, constructs an
`IngestionService`, and delegates. All business logic lives in the service.
"""

from typing import Any
from uuid import UUID

from engine.db import get_sessionmaker
from engine.queues import register
from engine.services import IngestionService


@register("ingest_job")
def ingest_job(payload: dict[str, Any]) -> None:
    vsf_id = UUID(payload["vsf_id"])
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        IngestionService(session).parse_and_chunk_vsf(vsf_id)


@register("embed_batch_job")
def embed_batch_job(payload: dict[str, Any]) -> None:
    vsf_id = UUID(payload["vsf_id"])
    chunk_ids = [UUID(c) for c in payload["chunk_ids"]]
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        IngestionService(session).embed_chunks(vsf_id, chunk_ids)
