from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from api.routers.projects.files import retry_file_processing
from api.services.file_service import (
    FileConflictError,
    FileNotFoundError,
    FileRetryUnavailableError,
    FileService,
)
from engine.services.ingestion_service import IngestionService


def file_service(status="failed", *, archived=False):
    project_id, file_id = uuid4(), uuid4()
    attachment = SimpleNamespace(id=uuid4(), status=status, error="parse failed", completed_at=None)
    row = SimpleNamespace(archived_at=object() if archived else None)
    service = object.__new__(FileService)
    service._files = Mock()
    service._files.get.return_value = row
    service._store_files = Mock()
    service._store_files.lock_by_file.return_value = [attachment]
    service._queue = Mock()
    service._session = Mock()
    service._to_dto = Mock(return_value="updated file")
    return service, project_id, file_id, attachment


def test_retry_preserves_attachment_and_scopes_lookups():
    service, project_id, file_id, attachment = file_service()
    assert service.retry_processing(project_id, file_id) == "updated file"
    service._files.get.assert_called_once_with(project_id, file_id)
    service._store_files.lock_by_file.assert_called_once_with(project_id, file_id)
    service._store_files.prepare_retry.assert_called_once_with(attachment)
    service._queue.enqueue.assert_called_once_with(
        "retry_ingest_job", {"store_file_id": str(attachment.id)}
    )
    service._session.commit.assert_called_once()
    service._store_files.delete.assert_not_called()


@pytest.mark.parametrize("status", ["completed", "in_progress"])
def test_retry_rejects_non_failed_files(status):
    service, project_id, file_id, _ = file_service(status)
    with pytest.raises(FileConflictError):
        service.retry_processing(project_id, file_id)
    service._queue.enqueue.assert_not_called()


def test_retry_rejects_missing_or_foreign_file():
    service, project_id, file_id, _ = file_service()
    service._files.get.return_value = None
    with pytest.raises(FileNotFoundError):
        service.retry_processing(project_id, file_id)
    service._store_files.lock_by_file.assert_not_called()


def test_retry_rejects_archived_file():
    service, project_id, file_id, _ = file_service(archived=True)
    with pytest.raises(FileConflictError):
        service.retry_processing(project_id, file_id)
    service._queue.enqueue.assert_not_called()


def test_retry_rolls_back_if_queue_is_unavailable():
    service, project_id, file_id, _ = file_service()
    service._queue.enqueue.side_effect = RuntimeError("queue offline")
    with pytest.raises(FileRetryUnavailableError):
        service.retry_processing(project_id, file_id)
    service._session.rollback.assert_called_once()
    service._session.commit.assert_not_called()


@pytest.mark.parametrize(
    "error,code",
    [
        (FileNotFoundError(), 404),
        (FileConflictError("Only failed files can be retried."), 409),
        (FileRetryUnavailableError("Try again."), 503),
    ],
)
def test_retry_route_maps_errors(error, code):
    service = Mock()
    service.retry_processing.side_effect = error
    with pytest.raises(HTTPException) as result:
        retry_file_processing(uuid4(), SimpleNamespace(project_id=uuid4()), service)
    assert result.value.status_code == code


def ingestion_service(status="in_progress", pending=None):
    service = object.__new__(IngestionService)
    service._session = Mock()
    service._store_files = Mock()
    service._store_files.lock_by_id.return_value = SimpleNamespace(
        status=status, pending_chunk_count=pending
    )
    service._chunks = Mock()
    service._queue = Mock()
    service._embedding = Mock()
    return service


def test_parse_retry_uses_existing_source_pipeline():
    service = ingestion_service()
    service.parse_and_chunk_store_file = Mock()
    store_file_id = uuid4()
    service.retry_store_file(store_file_id)
    service.parse_and_chunk_store_file.assert_called_once_with(store_file_id)


@pytest.mark.parametrize("status", ["failed", "completed"])
def test_retry_job_ignores_rolled_back_or_completed_requests(status):
    service = ingestion_service(status=status)
    service.retry_store_file(uuid4())
    service._chunks.list_unembedded_ids.assert_not_called()
    service._queue.enqueue.assert_not_called()


def test_embedding_retry_only_schedules_missing_chunks_in_batches():
    service = ingestion_service(pending=300)
    ids = [uuid4() for _ in range(101)]
    service._chunks.list_unembedded_ids.return_value = ids
    store_file_id = uuid4()
    service.retry_store_file(store_file_id)
    service._store_files.set_pending_chunk_count.assert_called_once_with(store_file_id, 101)
    jobs = service._queue.enqueue.call_args_list
    assert [len(call.args[1]["chunk_ids"]) for call in jobs] == [100, 1]
    assert [value for call in jobs for value in call.args[1]["chunk_ids"]] == list(map(str, ids))


def test_retry_finishes_when_all_chunks_are_already_embedded():
    service = ingestion_service(pending=0)
    service._chunks.list_unembedded_ids.return_value = []
    store_file_id = uuid4()
    service.retry_store_file(store_file_id)
    service._store_files.mark_completed.assert_called_once()
    service._queue.enqueue.assert_called_once_with(
        "summarize_job", {"store_file_id": str(store_file_id)}
    )


def test_duplicate_embedding_delivery_never_decrements_pending_again():
    service = ingestion_service(pending=0)
    service._chunks.lock_unembedded_by_ids.return_value = []
    service.embed_chunks(uuid4(), [uuid4()])
    service._embedding.embed.assert_not_called()
    service._store_files.decrement_pending.assert_not_called()


def test_embedding_counts_only_the_locked_unfinished_rows():
    service = ingestion_service(pending=1)
    chunk = SimpleNamespace(project_id=uuid4(), content="Sample text", embedding=None)
    service._chunks.lock_unembedded_by_ids.return_value = [chunk]
    service._embedding.embed.return_value = [[0.1, 0.2]]
    service._store_files.decrement_pending.return_value = 0
    store_file_id = uuid4()
    service.embed_chunks(store_file_id, [uuid4(), uuid4()])
    assert chunk.embedding == [0.1, 0.2]
    service._store_files.decrement_pending.assert_called_once_with(store_file_id, 1)


def test_retry_returns_to_failed_if_embedding_queue_is_unavailable():
    service = ingestion_service(pending=1)
    service._chunks.list_unembedded_ids.return_value = [uuid4()]
    service._queue.enqueue.side_effect = RuntimeError("queue offline")
    store_file_id = uuid4()
    service.retry_store_file(store_file_id)
    service._store_files.mark_failed.assert_called_once_with(
        store_file_id, "queue failed: indexing could not be scheduled"
    )


def test_retry_endpoint_requires_authentication():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.routers.projects.files import router

    app = FastAPI()
    app.include_router(router)
    response = TestClient(app).post(f"/v1/projects/{uuid4()}/files/{uuid4()}/retry")
    assert response.status_code == 401
