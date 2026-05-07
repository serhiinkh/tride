"""Folder lifecycle: create / list / get / rename / delete.

Folders are project-scoped, hierarchical, and inherit project membership for
auth (the router-level `require_project_member()` dep is enough). Path
denormalization is the only twist: rename rewrites the prefix on the renamed
folder, every descendant folder, and every file inside the subtree, in one
transaction. Delete cascades via the FK chain — deleting a folder removes
its files (which removes their attachments + chunks).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.dto import FolderDTO
from engine.models import File, Folder
from engine.repositories import FolderRepository

_NAME_MAX = 255
# Forbid characters that would break the path-as-string convention.
_FORBIDDEN_NAME_CHARS = {"/", "\\", "\x00"}


class FolderNotFoundError(LookupError):
    """Raised when a folder doesn't exist (or doesn't belong to the project)."""


class FolderNameConflictError(ValueError):
    """Raised when create/rename would collide with a sibling folder."""


class FolderNameInvalidError(ValueError):
    """Raised when the folder name is empty, too long, or contains forbidden
    characters (slashes, NUL)."""


class FolderService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._folders = FolderRepository(session)

    def create(
        self,
        *,
        project_id: UUID,
        parent_folder_id: UUID | None,
        name: str,
    ) -> FolderDTO:
        self._validate_name(name)

        parent_path = "/"
        if parent_folder_id is not None:
            parent = self._folders.find_by_id(parent_folder_id)
            if parent is None or parent.project_id != project_id:
                raise FolderNotFoundError(str(parent_folder_id))
            parent_path = parent.path

        if self._folders.find_by_parent_and_name(project_id, parent_folder_id, name):
            raise FolderNameConflictError(name)

        folder = Folder(
            project_id=project_id,
            parent_folder_id=parent_folder_id,
            name=name,
            path=f"{parent_path}{name}/",
        )
        self._folders.add(folder)
        self._session.commit()
        return FolderDTO.model_validate(folder)

    def list(self, *, project_id: UUID) -> list[FolderDTO]:
        return [
            FolderDTO.model_validate(f)
            for f in self._folders.list_by_project(project_id)
        ]

    def get(self, *, project_id: UUID, folder_id: UUID) -> FolderDTO:
        folder = self._folders.find_by_id(folder_id)
        if folder is None or folder.project_id != project_id:
            raise FolderNotFoundError(str(folder_id))
        return FolderDTO.model_validate(folder)

    def rename(
        self, *, project_id: UUID, folder_id: UUID, new_name: str
    ) -> FolderDTO:
        self._validate_name(new_name)
        folder = self._folders.find_by_id(folder_id)
        if folder is None or folder.project_id != project_id:
            raise FolderNotFoundError(str(folder_id))
        if new_name == folder.name:
            return FolderDTO.model_validate(folder)

        if self._folders.find_by_parent_and_name(
            project_id, folder.parent_folder_id, new_name
        ):
            raise FolderNameConflictError(new_name)

        # Compute new path prefix. Every row whose path starts with the old
        # prefix gets the prefix swapped — covers the renamed folder itself,
        # every nested subfolder, and every file in any of them.
        old_prefix = folder.path
        # Old prefix ends in `<name>/`; strip that to get the parent's path.
        parent_path = old_prefix[: -len(folder.name) - 1]
        new_prefix = f"{parent_path}{new_name}/"

        folder.name = new_name
        # Flush so the renamed folder's name lands before the bulk UPDATE
        # rewrites paths (the UPDATE matches on path-prefix, not name).
        self._session.flush()
        self._folders.rewrite_path_prefix(project_id, old_prefix, new_prefix)
        self._session.commit()
        # Reload because rewrite_path_prefix bypassed the ORM.
        self._session.refresh(folder)
        return FolderDTO.model_validate(folder)

    def delete(self, *, project_id: UUID, folder_id: UUID) -> None:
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
            file_svc.delete(project_id, f.id)

        # FK cascade removes descendant folder rows.
        self._folders.delete(folder)
        self._session.commit()

    @staticmethod
    def _validate_name(name: str) -> None:
        stripped = name.strip()
        if not stripped:
            raise FolderNameInvalidError("name cannot be empty")
        if len(stripped) > _NAME_MAX:
            raise FolderNameInvalidError(f"name exceeds {_NAME_MAX} chars")
        if any(ch in stripped for ch in _FORBIDDEN_NAME_CHARS):
            raise FolderNameInvalidError(
                "name cannot contain '/', '\\\\' or NUL characters"
            )
