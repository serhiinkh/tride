from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from engine.services import ingestion_service
from engine.services.ingestion_service import NO_TEXT_ERROR, IngestionService


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> IngestionService:
    monkeypatch.setattr(ingestion_service, "parse_and_chunk_remote", lambda **_: [])
    monkeypatch.setattr(
        ingestion_service,
        "get_settings",
        lambda: SimpleNamespace(parse_service_url="http://parse"),
    )
    service = IngestionService.__new__(IngestionService)
    service._session = MagicMock()
    service._files = MagicMock()
    service._store_files = MagicMock()
    service._store_files.lock_by_id.return_value.pending_chunk_count = None
    service._notes = MagicMock()
    service._notes.list_by_files.return_value = []
    service._queue = MagicMock()
    return service


@pytest.mark.parametrize("filename", ["photo.png", "deck.pptx", "scan.PDF"])
def test_file_without_readable_text_is_reported(service: IngestionService, filename: str) -> None:
    service._files.get_by_id.return_value.filename = filename
    store_file_id = uuid4()

    service.parse_and_chunk_store_file(store_file_id)

    service._store_files.mark_failed.assert_called_once_with(store_file_id, NO_TEXT_ERROR)
    service._store_files.mark_completed.assert_not_called()


def test_empty_note_is_completed(service: IngestionService) -> None:
    service._files.get_by_id.return_value.filename = "todo.md"

    service.parse_and_chunk_store_file(uuid4())

    service._store_files.mark_completed.assert_called_once()
    service._store_files.mark_failed.assert_not_called()


def test_a_photo_with_a_note_stays_searchable(service: IngestionService) -> None:
    service._files.get_by_id.return_value.filename = "photo.png"
    service._notes.list_by_files.return_value = [MagicMock()]

    service.parse_and_chunk_store_file(uuid4())

    service._store_files.mark_completed.assert_called_once()
    assert service._queue.enqueue_with.call_args.args[1] == "index_file_notes_job"
