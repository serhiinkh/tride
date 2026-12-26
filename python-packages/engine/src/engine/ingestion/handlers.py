"""Queue handlers for the two-stage ingestion pipeline.

These are thin shims: each handler opens a session, constructs an
`IngestionService`, and delegates. All business logic lives in the service.

`IngestionService` is imported lazily inside each handler to avoid an
import cycle: `engine.services` → `IngestionService` → `engine.ingestion`
(via `docling_pipeline`) → `__init__` → `handlers` → `engine.services`.
"""

import logging
from typing import Any
from uuid import UUID

from engine.db import get_sessionmaker
from engine.queues import register

log = logging.getLogger(__name__)


@register("ingest_job")
def ingest_job(payload: dict[str, Any]) -> None:
    from engine.services import IngestionService  # lazy: see module docstring

    store_file_id = UUID(payload["store_file_id"])
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        IngestionService(session).parse_and_chunk_store_file(store_file_id)


@register("embed_batch_job")
def embed_batch_job(payload: dict[str, Any]) -> None:
    from engine.services import IngestionService  # lazy: see module docstring

    store_file_id = UUID(payload["store_file_id"])
    chunk_ids = [UUID(c) for c in payload["chunk_ids"]]
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        IngestionService(session).embed_chunks(store_file_id, chunk_ids)


@register("index_file_notes_job")
def index_file_notes_job(payload: dict[str, Any]) -> None:
    from engine.services import IngestionService  # lazy: see module docstring

    with get_sessionmaker()() as session:
        IngestionService(session).index_file_notes(UUID(payload["file_id"]))


@register("retry_ingest_job")
def retry_ingest_job(payload: dict[str, Any]) -> None:
    from engine.services import IngestionService

    with get_sessionmaker()() as session:
        IngestionService(session).retry_store_file(UUID(payload["store_file_id"]))


@register("summarize_job")
def summarize_job(payload: dict[str, Any]) -> None:
    """Generate per-doc summary + label after ingestion completes.
    Enqueued by `IngestionService._finish_batch` once embedding is done."""
    from engine.services import SummarizationService  # lazy: see module docstring

    store_file_id = UUID(payload["store_file_id"])
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        SummarizationService(session).summarize_store_file(store_file_id)


@register("connected_source_sync_job")
def connected_source_sync_job(payload: dict[str, Any]) -> None:
    from engine.services import (  # lazy: see module docstring
        ConnectedSourceNotFoundError,
        ConnectedSourceService,
    )

    connected_source_id = UUID(payload["connected_source_id"])
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        try:
            ConnectedSourceService(session).sync_source(connected_source_id)
        except ConnectedSourceNotFoundError:
            log.info("skipping sync for deleted connected source %s", connected_source_id)


@register("connected_sources_due_job")
def connected_sources_due_job(payload: dict[str, Any]) -> None:
    from engine.services import ConnectedSourceService  # lazy: see module docstring

    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        ConnectedSourceService(session).enqueue_due_sources(
            include_failed=payload.get("include_failed") is True
        )
