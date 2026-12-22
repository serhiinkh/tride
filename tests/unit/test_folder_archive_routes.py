from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

import api.routers.projects.folders as folders_router
from api.auth.membership import MemberContext, Role
from api.services import FolderNotFoundError
from engine.dto import FolderDTO, UserDTO
from engine.services import Actor


def test_archive_folder_returns_archived_folder() -> None:
    project_id = uuid4()
    folder_id = uuid4()
    archived_at = datetime(2026, 5, 17, tzinfo=timezone.utc)
    service = FakeFolderService(folder=_folder(project_id, folder_id, archived_at=archived_at))

    response = folders_router.archive_folder(
        folder_id=folder_id,
        ctx=_member(project_id),
        svc=service,
    )

    assert response.archived_at == archived_at
    assert service.archive_args == (project_id, folder_id)


def test_restore_folder_returns_active_folder() -> None:
    project_id = uuid4()
    folder_id = uuid4()
    service = FakeFolderService(folder=_folder(project_id, folder_id))

    response = folders_router.restore_folder(
        folder_id=folder_id,
        ctx=_member(project_id),
        svc=service,
    )

    assert response.archived_at is None
    assert service.restore_args == (project_id, folder_id)


def test_archive_folder_returns_404_for_missing_folder() -> None:
    service = FakeFolderService(archive_error=FolderNotFoundError("missing"))

    with pytest.raises(HTTPException) as exc:
        folders_router.archive_folder(
            folder_id=uuid4(),
            ctx=_member(uuid4()),
            svc=service,
        )

    assert exc.value.status_code == 404


class FakeFolderService:
    def __init__(
        self,
        *,
        folder: FolderDTO | None = None,
        archive_error: Exception | None = None,
        restore_error: Exception | None = None,
    ) -> None:
        self.folder = folder
        self.archive_error = archive_error
        self.restore_error = restore_error
        self.archive_args: tuple[UUID, UUID] | None = None
        self.restore_args: tuple[UUID, UUID] | None = None

    def archive(self, *, project_id: UUID, folder_id: UUID, actor: Actor) -> FolderDTO:
        assert actor.via == "web" and actor.user_id is not None
        self.archive_args = (project_id, folder_id)
        if self.archive_error:
            raise self.archive_error
        assert self.folder is not None
        return self.folder

    def restore(self, *, project_id: UUID, folder_id: UUID, actor: Actor) -> FolderDTO:
        assert actor.via == "web" and actor.user_id is not None
        self.restore_args = (project_id, folder_id)
        if self.restore_error:
            raise self.restore_error
        assert self.folder is not None
        return self.folder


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


def _folder(
    project_id: UUID,
    folder_id: UUID,
    *,
    archived_at: datetime | None = None,
) -> FolderDTO:
    now = datetime(2026, 5, 16, tzinfo=timezone.utc)
    return FolderDTO(
        id=folder_id,
        project_id=project_id,
        parent_folder_id=None,
        name="Archive me",
        path=f"/{folder_id}/",
        display_path="/Archive me/",
        created_at=now,
        updated_at=now,
        archived_at=archived_at,
    )
