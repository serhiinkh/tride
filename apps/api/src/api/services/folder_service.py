"""Folder lifecycle: create / list / get / rename / delete.

Folders are project-scoped, hierarchical, and inherit project membership for
auth (the router-level `require_project_member()` dep is enough). Folder
names are not unique; identity is the folder UUID. The denormalized `path`
is therefore an internal id-based subtree key used for prefix operations,
while API responses also carry a human display path.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.folder_paths import display_path_for_folder, internal_folder_path
from engine.dto import FolderDTO
from engine.models import File, Folder
from engine.names import has_control_chars
from engine.repositories import FileRepository, FolderRepository
from engine.services import Actor, ChangeRecorder, FileChange

_NAME_MAX = 255
# Forbid characters that would break the path-as-string convention.
_FORBIDDEN_NAME_CHARS = {"/", "\\"}


class FolderNotFoundError(LookupError):
    """Raised when a folder doesn't exist (or doesn't belong to the project)."""


class FolderNameInvalidError(ValueError):
    """Raised when the folder name is empty, too long, or contains forbidden
    characters (slashes, NUL)."""


class FolderService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._folders = FolderRepository(session)
        self._files = FileRepository(session)
        self._changes = ChangeRecorder(session)

    def create(
        self,
        *,
        project_id: UUID,
        parent_folder_id: UUID | None,
        name: str,
    ) -> FolderDTO:
        self._validate_name(name)

        parent_path = "/"
        parent_archived_at = None
        if parent_folder_id is not None:
            parent = self._folders.find_by_id(parent_folder_id)
            if parent is None or parent.project_id != project_id:
                raise FolderNotFoundError(str(parent_folder_id))
            parent_path = parent.path
            parent_archived_at = parent.archived_at

        folder_id = uuid4()

        folder = Folder(
            id=folder_id,
            project_id=project_id,
            parent_folder_id=parent_folder_id,
            name=name,
            path=internal_folder_path(parent_path, folder_id),
            archived_at=parent_archived_at,
        )
        self._folders.add(folder)
        self._session.commit()
        return self._to_dto(folder)

    def list(self, *, project_id: UUID, active_only: bool = False) -> list[FolderDTO]:
        folders = self._folders.list_by_project(project_id, active_only=active_only)
        return [self._to_dto(f, folders) for f in folders]

    def get(self, *, project_id: UUID, folder_id: UUID) -> FolderDTO:
        folder = self._folders.find_by_id(folder_id)
        if folder is None or folder.project_id != project_id:
            raise FolderNotFoundError(str(folder_id))
        return self._to_dto(folder)

    def rename(self, *, project_id: UUID, folder_id: UUID, new_name: str) -> FolderDTO:
        self._validate_name(new_name)
        folder = self._folders.find_by_id(folder_id)
        if folder is None or folder.project_id != project_id:
            raise FolderNotFoundError(str(folder_id))
        if new_name == folder.name:
            return self._to_dto(folder)

        folder.name = new_name
        self._session.commit()
        self._session.refresh(folder)
        return self._to_dto(folder)

    def delete(self, *, project_id: UUID, folder_id: UUID, actor: Actor) -> None:
        """Delete a folder and everything beneath it.

        We can't rely on a raw FK cascade because ``StoreFile.file_id`` is
        intentionally ``ON DELETE RESTRICT`` (a defensive guard against
        accidental file loss). Instead, walk the path-prefix to find every
        file in the subtree and delete each via FileService — that path
        knows how to clean up attachments + chunks + storage blobs first.
        Then deleting the folder lets the FK cascade clean up the descendant
        ``folders`` rows on its own.
        """
        from api.services.file_service import FileService

        folder = self._folders.find_by_id(folder_id)
        if folder is None or folder.project_id != project_id:
            raise FolderNotFoundError(str(folder_id))

        files_in_subtree = list(
            self._session.execute(
                select(File).where(
                    File.project_id == project_id,
                    File.folder_path.like(folder.path + "%"),
                )
            ).scalars()
        )
        file_svc = FileService(self._session)
        for f in files_in_subtree:
            file_svc.delete(project_id, f.id, actor=actor)

        # FK cascade removes descendant folder rows.
        self._folders.delete(folder)
        self._session.commit()

    def archive(self, *, project_id: UUID, folder_id: UUID, actor: Actor) -> FolderDTO:
        folder = self._folders.find_by_id(folder_id)
        if folder is None or folder.project_id != project_id:
            raise FolderNotFoundError(str(folder_id))
        archived_at = datetime.now(timezone.utc)
        affected = self._files.list_in_subtree(project_id, folder.path, archived=False)
        self._folders.set_archived_at_for_subtree(
            project_id=project_id,
            folder_path=folder.path,
            archived_at=archived_at,
        )
        self._changes.record(
            project_id, actor, *(FileChange(f.id, f.filename, "archived") for f in affected)
        )
        self._session.commit()
        self._session.refresh(folder)
        return self._to_dto(folder)

    def restore(self, *, project_id: UUID, folder_id: UUID, actor: Actor) -> FolderDTO:
        folder = self._folders.find_by_id(folder_id)
        if folder is None or folder.project_id != project_id:
            raise FolderNotFoundError(str(folder_id))
        affected = self._files.list_in_subtree(project_id, folder.path, archived=True)
        self._folders.set_archived_at_for_subtree(
            project_id=project_id,
            folder_path=folder.path,
            archived_at=None,
        )
        self._changes.record(
            project_id, actor, *(FileChange(f.id, f.filename, "unarchived") for f in affected)
        )
        self._session.commit()
        self._session.refresh(folder)
        return self._to_dto(folder)

    @staticmethod
    def _validate_name(name: str) -> None:
        stripped = name.strip()
        if not stripped:
            raise FolderNameInvalidError("name cannot be empty")
        if len(stripped) > _NAME_MAX:
            raise FolderNameInvalidError(f"name exceeds {_NAME_MAX} chars")
        if any(ch in stripped for ch in _FORBIDDEN_NAME_CHARS) or has_control_chars(stripped):
            raise FolderNameInvalidError(
                "name cannot contain '/', '\\\\', line breaks or control characters"
            )

    def _to_dto(
        self,
        folder: Folder,
        project_folders: list[Folder] | None = None,
    ) -> FolderDTO:
        folders = project_folders or self._folders.list_by_project(folder.project_id)
        by_id = {f.id: f for f in folders}
        by_id[folder.id] = folder
        dto = FolderDTO.model_validate(folder)
        return dto.model_copy(update={"display_path": display_path_for_folder(folder, by_id)})
