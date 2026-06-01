from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from engine.config import get_settings
from engine.services.ingestion_service import IngestionService


def test_ingestion_requires_parse_service_url(monkeypatch) -> None:
    get_settings.cache_clear()
    monkeypatch.setenv("PARSE_SERVICE_URL", "")

    store_file_id = uuid4()
    file_id = uuid4()
    failed: list[tuple[object, str]] = []

    class StoreFiles:
        def lock_by_id(self, requested_id):
            assert requested_id == store_file_id
            return SimpleNamespace(id=store_file_id, file_id=file_id, pending_chunk_count=None)

        def mark_failed(self, requested_id, reason: str) -> None:
            failed.append((requested_id, reason))

    class Files:
        def get_by_id(self, requested_id):
            assert requested_id == file_id
            return SimpleNamespace(storage_key="files/example.pdf", filename="example.pdf")

    class Session:
        def __init__(self) -> None:
            self.commits = 0

        def commit(self) -> None:
            self.commits += 1

    session = Session()
    service = object.__new__(IngestionService)
    service._store_files = StoreFiles()
    service._files = Files()
    service._session = session

    service.parse_and_chunk_store_file(store_file_id)

    assert failed == [(store_file_id, "PARSE_SERVICE_URL must be set")]
    assert session.commits == 1
    get_settings.cache_clear()
