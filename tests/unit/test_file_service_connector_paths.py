from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from api.services.file_service import FileService


def test_connector_file_display_path_uses_synced_source_path() -> None:
    project_id = uuid4()
    file_id = uuid4()
    service = FileService.__new__(FileService)
    service._labels = {file_id: (None, [])}
    service._public = {file_id: False}

    dto = service._to_dto(  # noqa: SLF001
        SimpleNamespace(
            id=file_id,
            project_id=project_id,
            folder_id=None,
            folder_path="/Drive Root/Research",
            filename="notes.md",
            mime_type="text/markdown",
            byte_size=12,
            sha256="a" * 64,
            storage_key=f"{project_id}/{file_id}",
            source_type="connector",
            source_provider="google_drive",
            external_id="drive-file-1",
            created_at=datetime(2026, 5, 24, tzinfo=timezone.utc),
            archived_at=None,
        ),
        [],
        0,
    )

    assert dto.folder_path == "/Drive Root/Research"
    assert dto.folder_display_path == "/Drive Root/Research"


def test_root_direct_upload_still_displays_project_root() -> None:
    project_id = uuid4()
    file_id = uuid4()
    service = FileService.__new__(FileService)
    service._labels = {file_id: (None, [])}
    service._public = {file_id: False}

    dto = service._to_dto(  # noqa: SLF001
        SimpleNamespace(
            id=file_id,
            project_id=project_id,
            folder_id=None,
            folder_path="/internal-ignored-for-root-direct-upload",
            filename="notes.md",
            mime_type="text/markdown",
            byte_size=12,
            sha256="a" * 64,
            storage_key=f"{project_id}/{file_id}",
            source_type="direct_upload",
            source_provider=None,
            external_id=None,
            created_at=datetime(2026, 5, 24, tzinfo=timezone.utc),
            archived_at=None,
        ),
        [],
        0,
    )

    assert dto.folder_display_path == "/"
