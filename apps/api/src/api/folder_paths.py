from __future__ import annotations

from typing import Protocol
from uuid import UUID


class FolderLike(Protocol):
    id: UUID
    parent_folder_id: UUID | None
    name: str


def internal_folder_path(parent_path: str, folder_id: UUID) -> str:
    return f"{parent_path}{folder_id}/"


def display_path_for_folder(
    folder: FolderLike,
    folders_by_id: dict[UUID, FolderLike],
) -> str:
    names: list[str] = []
    cursor: FolderLike | None = folder
    seen: set[UUID] = set()
    while cursor is not None and cursor.id not in seen:
        seen.add(cursor.id)
        names.append(cursor.name)
        cursor = (
            folders_by_id.get(cursor.parent_folder_id)
            if cursor.parent_folder_id is not None
            else None
        )
    names.reverse()
    return "/" + "/".join(names) + "/"


def display_path_for_folder_id(
    folder_id: UUID | None,
    folders_by_id: dict[UUID, FolderLike],
) -> str:
    if folder_id is None:
        return "/"
    folder = folders_by_id.get(folder_id)
    if folder is None:
        return "/"
    return display_path_for_folder(folder, folders_by_id)
