from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

import api.routers.projects.files as files_router
from api.auth.membership import MemberContext, Role
from api.dto import FileDTO, StoreFileDTO
from api.schemas import EditableTextUpdate, FileMetadataUpdate
from api.services import (
    EditableTextUnsupportedError,
    FileConflictError,
    FileMetadataUnsupportedError,
    FileNotFoundError,
)
from api.services.file_service import FolderNotFoundError
from engine.dto import UserDTO
from engine.services import Actor


def test_get_file_text_returns_direct_upload_content() -> None:
    project_id = uuid4()
    file_id = uuid4()
    service = FakeFileService(text=("# Notes\n", "a" * 64))

    response = files_router.get_file_text(
        file_id=file_id,
        member=_member(project_id),
        files=service,
    )

    assert response.content == "# Notes\n"
    assert response.sha256 == "a" * 64
    assert service.read_args == (project_id, file_id)


def test_get_file_text_rejects_unsupported_or_connector_files() -> None:
    service = FakeFileService(
        read_error=EditableTextUnsupportedError("connector-backed files are read-only")
    )

    with pytest.raises(HTTPException) as exc:
        files_router.get_file_text(
            file_id=uuid4(),
            member=_member(uuid4()),
            files=service,
        )

    assert exc.value.status_code == 415


def test_update_file_text_saves_with_expected_sha() -> None:
    project_id = uuid4()
    file_id = uuid4()
    service = FakeFileService(file=_file(project_id, file_id, sha="b" * 64))

    response = files_router.update_file_text(
        file_id=file_id,
        body=EditableTextUpdate(content="# Updated\n", expected_sha256="a" * 64, reason="New date"),
        member=_member(project_id),
        files=service,
    )

    assert response.sha256 == "b" * 64
    assert response.source_type == "direct_upload"
    assert response.attachments[0].status == "in_progress"
    assert service.update_args == (project_id, file_id, "# Updated\n", "a" * 64, "New date")


def test_update_file_text_returns_conflict_for_stale_sha() -> None:
    service = FakeFileService(update_error=FileConflictError("file changed"))

    with pytest.raises(HTTPException) as exc:
        files_router.update_file_text(
            file_id=uuid4(),
            body=EditableTextUpdate(content="# Updated\n", expected_sha256="a" * 64),
            member=_member(uuid4()),
            files=service,
        )

    assert exc.value.status_code == 409


def test_update_file_text_returns_404_for_missing_file() -> None:
    service = FakeFileService(update_error=FileNotFoundError("missing"))

    with pytest.raises(HTTPException) as exc:
        files_router.update_file_text(
            file_id=uuid4(),
            body=EditableTextUpdate(content="# Updated\n", expected_sha256="a" * 64),
            member=_member(uuid4()),
            files=service,
        )

    assert exc.value.status_code == 404


def test_update_file_metadata_renames_file() -> None:
    project_id = uuid4()
    file_id = uuid4()
    service = FakeFileService(file=_file(project_id, file_id, sha="b" * 64))

    response = files_router.update_file_metadata(
        file_id=file_id,
        body=FileMetadataUpdate(filename="updated.md"),
        member=_member(project_id),
        files=service,
    )

    assert response.filename == "notes.md"
    assert service.metadata_args == (project_id, file_id, "updated.md", None, False)


def test_update_file_metadata_moves_to_root() -> None:
    project_id = uuid4()
    file_id = uuid4()
    service = FakeFileService(file=_file(project_id, file_id, sha="b" * 64))

    files_router.update_file_metadata(
        file_id=file_id,
        body=FileMetadataUpdate(folder_id=None),
        member=_member(project_id),
        files=service,
    )

    assert service.metadata_args == (project_id, file_id, None, None, True)


def test_update_file_metadata_rejects_connector_file() -> None:
    service = FakeFileService(
        metadata_error=FileMetadataUnsupportedError("connector-backed files are read-only")
    )

    with pytest.raises(HTTPException) as exc:
        files_router.update_file_metadata(
            file_id=uuid4(),
            body=FileMetadataUpdate(filename="updated.md"),
            member=_member(uuid4()),
            files=service,
        )

    assert exc.value.status_code == 415


def test_update_file_metadata_returns_404_for_missing_folder() -> None:
    service = FakeFileService(metadata_error=FolderNotFoundError("missing"))

    with pytest.raises(HTTPException) as exc:
        files_router.update_file_metadata(
            file_id=uuid4(),
            body=FileMetadataUpdate(folder_id=uuid4()),
            member=_member(uuid4()),
            files=service,
        )

    assert exc.value.status_code == 404


def test_archive_file_returns_archived_file() -> None:
    project_id = uuid4()
    file_id = uuid4()
    archived_at = datetime(2026, 5, 17, tzinfo=timezone.utc)
    service = FakeFileService(
        file=_file(project_id, file_id, sha="b" * 64, archived_at=archived_at)
    )

    response = files_router.archive_file(
        file_id=file_id,
        member=_member(project_id),
        files=service,
    )

    assert response.archived_at == archived_at
    assert service.archive_args == (project_id, file_id)


def test_restore_file_returns_active_file() -> None:
    project_id = uuid4()
    file_id = uuid4()
    service = FakeFileService(file=_file(project_id, file_id, sha="b" * 64))

    response = files_router.restore_file(
        file_id=file_id,
        member=_member(project_id),
        files=service,
    )

    assert response.archived_at is None
    assert service.restore_args == (project_id, file_id)


def test_archive_file_returns_404_for_missing_file() -> None:
    service = FakeFileService(archive_error=FileNotFoundError("missing"))

    with pytest.raises(HTTPException) as exc:
        files_router.archive_file(
            file_id=uuid4(),
            member=_member(uuid4()),
            files=service,
        )

    assert exc.value.status_code == 404


class FakeFileService:
    def __init__(
        self,
        *,
        text: tuple[str, str] | None = None,
        file: FileDTO | None = None,
        read_error: Exception | None = None,
        update_error: Exception | None = None,
        metadata_error: Exception | None = None,
        archive_error: Exception | None = None,
        restore_error: Exception | None = None,
    ) -> None:
        self.text = text
        self.file = file
        self.read_error = read_error
        self.update_error = update_error
        self.metadata_error = metadata_error
        self.archive_error = archive_error
        self.restore_error = restore_error
        self.read_args: tuple[UUID, UUID] | None = None
        self.update_args: tuple[UUID, UUID, str, str, str | None] | None = None
        self.metadata_args: tuple[UUID, UUID, str | None, UUID | None, bool] | None = None
        self.archive_args: tuple[UUID, UUID] | None = None
        self.restore_args: tuple[UUID, UUID] | None = None

    def read_editable_text(self, project_id: UUID, file_id: UUID) -> tuple[str, str]:
        self.read_args = (project_id, file_id)
        if self.read_error:
            raise self.read_error
        assert self.text is not None
        return self.text

    def update_editable_text(
        self,
        *,
        project_id: UUID,
        file_id: UUID,
        content: str,
        expected_sha256: str,
        actor: Actor,
        reason: str | None = None,
    ) -> FileDTO:
        assert actor.via == "web" and actor.user_id is not None
        self.update_args = (project_id, file_id, content, expected_sha256, reason)
        if self.update_error:
            raise self.update_error
        assert self.file is not None
        return self.file

    def update_metadata(
        self,
        *,
        project_id: UUID,
        file_id: UUID,
        actor: Actor,
        filename: str | None = None,
        folder_id: UUID | None = None,
        folder_id_provided: bool = False,
    ) -> FileDTO:
        assert actor.via == "web" and actor.user_id is not None
        self.metadata_args = (
            project_id,
            file_id,
            filename,
            folder_id,
            folder_id_provided,
        )
        if self.metadata_error:
            raise self.metadata_error
        assert self.file is not None
        return self.file

    def archive(self, project_id: UUID, file_id: UUID, *, actor: Actor) -> FileDTO:
        assert actor.via == "web" and actor.user_id is not None
        self.archive_args = (project_id, file_id)
        if self.archive_error:
            raise self.archive_error
        assert self.file is not None
        return self.file

    def restore(self, project_id: UUID, file_id: UUID, *, actor: Actor) -> FileDTO:
        assert actor.via == "web" and actor.user_id is not None
        self.restore_args = (project_id, file_id)
        if self.restore_error:
            raise self.restore_error
        assert self.file is not None
        return self.file


def _member(project_id: UUID) -> MemberContext:
    return MemberContext(
        user=UserDTO(
            id=uuid4(),
            email="member@example.com",
            name="Member",
            is_admin=False,
            created_at=datetime(2026, 5, 16, tzinfo=timezone.utc),
        ),
        project_id=project_id,
        role=Role.member,
    )


def _file(
    project_id: UUID,
    file_id: UUID,
    *,
    sha: str,
    archived_at: datetime | None = None,
) -> FileDTO:
    now = datetime(2026, 5, 16, tzinfo=timezone.utc)
    return FileDTO(
        id=file_id,
        project_id=project_id,
        filename="notes.md",
        mime_type="text/markdown",
        byte_size=10,
        sha256=sha,
        storage_key=f"{project_id}/{file_id}",
        source_type="direct_upload",
        source_provider=None,
        external_id=None,
        created_at=now,
        archived_at=archived_at,
        attachments=[
            StoreFileDTO(
                id=uuid4(),
                project_id=project_id,
                store_id=uuid4(),
                file_id=file_id,
                status="in_progress",
                attributes={},
                chunking_strategy={},
                pending_chunk_count=None,
                error=None,
                created_at=now,
                completed_at=None,
            )
        ],
    )
