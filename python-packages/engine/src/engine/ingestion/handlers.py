"""Queue handlers for the two-stage ingestion pipeline.

These are thin shims: each handler opens a session, constructs an
`IngestionService`, and delegates. All business logic lives in the service.

`IngestionService` is imported lazily inside each handler to avoid an
import cycle: `engine.services` → `IngestionService` → `engine.ingestion`
(via `docling_pipeline`) → `__init__` → `handlers` → `engine.services`.
"""

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from engine.db import get_sessionmaker
from engine.queues import get_queue, register
from engine.repositories import ConnectedSourceRepository, ProjectRepository
from engine.storage import get_file_storage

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


@register("delete_project_files_job")
def delete_project_files_job(payload: dict[str, Any]) -> None:
    """Remove the files, saved versions and logo of a deleted project. Enqueued by
    `ProjectService.delete` before its commit, so `lock` waits for that commit."""
    project_id = UUID(payload["project_id"])
    with get_sessionmaker()() as session:
        if ProjectRepository(session).lock(project_id) is not None:
            log.warning("project %s was not deleted, keeping its files", project_id)
            return
    storage = get_file_storage()
    storage.delete_folder(str(project_id))
    storage.delete_folder(f"avatars/projects/{project_id}")


@register("connect_document_job")
def connect_document_job(payload: dict[str, Any]) -> None:
    from engine.services import DocumentCardService  # lazy: see module docstring

    with get_sessionmaker()() as session:
        DocumentCardService(session).connect(UUID(payload["file_id"]))


@register("compare_sections_job")
def compare_sections_job(payload: dict[str, Any]) -> None:
    from engine.services import DocumentCardService  # lazy: see module docstring

    with get_sessionmaker()() as session:
        DocumentCardService(session).compare([UUID(card_id) for card_id in payload["card_ids"]])


@register("connected_source_sync_job")
def connected_source_sync_job(payload: dict[str, Any]) -> None:
    from engine.services import (  # lazy: see module docstring
        ConnectedSourceNotFoundError,
        ConnectedSourceService,
        GoogleGroupsService,
    )

    connected_source_id = UUID(payload["connected_source_id"])
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        try:
            ConnectedSourceService(session).sync_source(connected_source_id)
            GoogleGroupsService(session).enqueue_if_due()
        except ConnectedSourceNotFoundError:
            log.info("skipping sync for deleted connected source %s", connected_source_id)


@register("connected_source_access_job")
def connected_source_access_job(payload: dict[str, Any]) -> None:
    from engine.services import (  # lazy: see module docstring
        ConnectedSourceService,
        GoogleGroupsService,
    )

    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        ConnectedSourceService(session).check_access(UUID(payload["connected_source_id"]))
        GoogleGroupsService(session).enqueue_if_due()


@register("connected_source_changes_job")
def connected_source_changes_job(payload: dict[str, Any]) -> None:
    from engine.services import ConnectedSourceService  # lazy: see module docstring

    with get_sessionmaker()() as session:
        ConnectedSourceService(session).check_changes(UUID(payload["connected_source_id"]))


@register("jira_source_sync_job")
def jira_source_sync_job(payload: dict[str, Any]) -> None:
    from engine.services import JiraSyncService  # lazy: see module docstring

    started = payload.get("round_started")
    with get_sessionmaker()() as session:
        JiraSyncService(session).sync(
            UUID(payload["source_id"]), datetime.fromisoformat(started) if started else None
        )


@register("ticket_text_job")
def ticket_text_job(payload: dict[str, Any]) -> None:
    from engine.services import TicketTextService  # lazy: see module docstring

    with get_sessionmaker()() as session:
        TicketTextService(session).prepare(UUID(payload["source_id"]))


@register("google_groups_job")
def google_groups_job(payload: dict[str, Any]) -> None:
    from engine.services import GoogleGroupsService  # lazy: see module docstring

    with get_sessionmaker()() as session:
        GoogleGroupsService(session).refresh()


@register("delete_source_files_job")
def delete_source_files_job(payload: dict[str, Any]) -> None:
    """Remove the stored files of a disconnected source. Enqueued by
    `ConnectedSourceService.disconnect` before its commit, so `lock` waits for that commit."""
    source_id = UUID(payload["connected_source_id"])
    with get_sessionmaker()() as session:
        sources = ConnectedSourceRepository(session)
        if sources.lock(UUID(payload["project_id"]), source_id) is not None:
            log.warning("source %s was not disconnected, keeping its files", source_id)
            return
    storage = get_file_storage()
    for key in payload["keys"]:
        storage.delete(key)


@register("prepare_embeddings_job")
def prepare_embeddings_job(payload: dict[str, Any]) -> None:
    from engine.services import EmbeddingStateService  # lazy: see module docstring

    with get_sessionmaker()() as session:
        EmbeddingStateService(session).prepare(payload["set_id"], payload["step"])


@register("delete_embeddings_job")
def delete_embeddings_job(payload: dict[str, Any]) -> None:
    from engine.services import EmbeddingStateService  # lazy: see module docstring

    with get_sessionmaker()() as session:
        EmbeddingStateService(session).delete_vectors(payload["set_id"])


@register("connected_sources_due_job")
def connected_sources_due_job(payload: dict[str, Any]) -> None:
    # The only job that always comes again, so it also looks after the others.
    get_queue().send_forgotten()

    from engine.services import (  # lazy: see module docstring
        ConnectedSourceService,
        JiraSyncService,
        retry_failed_jobs,
    )

    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        retry_failed_jobs(session)
        ConnectedSourceService(session).enqueue_due_sources()
        JiraSyncService(session).enqueue_due()
