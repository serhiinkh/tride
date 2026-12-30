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
from engine.graph import get_graph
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
    """Remove the files, saved versions, logo and graph of a deleted project. Enqueued by
    `ProjectService.delete` before its commit, so `lock` waits for that commit."""
    project_id = UUID(payload["project_id"])
    with get_sessionmaker()() as session:
        if ProjectRepository(session).lock(project_id) is not None:
            log.warning("project %s was not deleted, keeping its files", project_id)
            return
    storage = get_file_storage()
    storage.delete_folder(str(project_id))
    storage.delete_folder(f"avatars/projects/{project_id}")
    if (graph := get_graph()) is not None:
        graph.remove_project(project_id)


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


@register("graph_card_job")
def graph_card_job(payload: dict[str, Any]) -> None:
    from engine.services import CardService  # lazy: see module docstring

    with get_sessionmaker()() as session:
        CardService(session).write_to_graph(UUID(payload["card_id"]))


@register("rebuild_graph_job")
def rebuild_graph_job(payload: dict[str, Any]) -> None:
    from engine.services import CardService  # lazy: see module docstring

    after = payload.get("after")
    with get_sessionmaker()() as session:
        CardService(session).rebuild_graph(
            UUID(payload["project_id"]), UUID(after) if after else None
        )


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


@register("connected_sources_due_job")
def connected_sources_due_job(payload: dict[str, Any]) -> None:
    # The only job that always comes again, so it also looks after the others.
    get_queue().send_forgotten()

    from engine.services import (  # lazy: see module docstring
        ConnectedSourceService,
        retry_failed_jobs,
    )

    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        retry_failed_jobs(session)
        ConnectedSourceService(session).enqueue_due_sources()
