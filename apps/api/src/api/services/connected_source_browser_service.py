from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto import FileDTO
from api.services.file_service import FileService
from engine.models import ConnectedSource, ConnectedSourceItem
from engine.readers import sees_whole_source
from engine.repositories import ConnectedSourceItemRepository, ConnectedSourceRepository
from engine.services import ConnectedSourceDTO, readable_error


class ConnectedSourceBrowserNotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class ConnectedSourceItemDTO:
    id: UUID
    connected_source_id: UUID
    project_id: UUID
    file_id: UUID | None
    item_type: str
    external_id: str
    parent_external_id: str | None
    name: str
    display_path: str
    provider_mime_type: str | None
    content_mime_type: str | None
    sync_status: str
    last_error: str | None
    trashed: bool
    ignored_at: datetime | None
    ignored_by_user_id: UUID | None
    provider_metadata: dict
    last_seen_at: datetime | None
    last_synced_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ConnectedSourceFileEntryDTO:
    item: ConnectedSourceItemDTO
    file: FileDTO


@dataclass(frozen=True)
class ConnectedSourceBrowserDTO:
    source: ConnectedSourceDTO
    current_folder: ConnectedSourceItemDTO | None
    breadcrumbs: list[ConnectedSourceItemDTO]
    folders: list[ConnectedSourceItemDTO]
    file_entries: list[ConnectedSourceFileEntryDTO]
    files: list[FileDTO]


class ConnectedSourceBrowserService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._sources = ConnectedSourceRepository(session)
        self._items = ConnectedSourceItemRepository(session)
        self._files = FileService(session)

    def visible_source_ids(self, project_id: UUID) -> set[UUID]:
        """Sources to show among the files. One without a file for this person is left out."""
        with_files = self._items.sources_with_files(project_id)
        return {
            source.id
            for source in self._sources.list_by_project(project_id)
            if source.id in with_files or sees_whole_source(self._session, source)
        }

    def list_items(
        self,
        *,
        project_id: UUID,
        source_id: UUID,
        parent_item_id: UUID | None = None,
    ) -> ConnectedSourceBrowserDTO:
        source = self._sources.get(project_id, source_id)
        if source is None or source.root_external_id is None:
            raise ConnectedSourceBrowserNotFoundError(str(source_id))
        # Folders without a file for this person are treated as if they were not there.
        shown = (
            None
            if sees_whole_source(self._session, source)
            else self._items.folders_with_files(source_id)
        )
        if shown is not None and source.root_external_id not in shown:
            raise ConnectedSourceBrowserNotFoundError(str(source_id))

        current_folder: ConnectedSourceItem | None = None
        parent_external_id = source.root_external_id
        if parent_item_id is not None:
            current_folder = self._items.get(project_id, source_id, parent_item_id)
            if current_folder is None or current_folder.item_type != "folder":
                raise ConnectedSourceBrowserNotFoundError(str(parent_item_id))
            if current_folder.sync_status == "deleted" or current_folder.trashed:
                raise ConnectedSourceBrowserNotFoundError(str(parent_item_id))
            if shown is not None and current_folder.external_id not in shown:
                raise ConnectedSourceBrowserNotFoundError(str(parent_item_id))
            parent_external_id = current_folder.external_id

        child_folders = self._items.list_children(
            source_id,
            parent_external_id,
            item_type="folder",
        )
        if shown is not None:
            child_folders = [item for item in child_folders if item.external_id in shown]
        child_file_items = self._items.list_children(
            source_id,
            parent_external_id,
            item_type="file",
        )
        files: list[FileDTO] = []
        file_entries: list[ConnectedSourceFileEntryDTO] = []
        for item in child_file_items:
            if item.file_id is None:
                continue
            try:
                file = self._files.get(project_id, item.file_id)
            except LookupError:
                continue
            files.append(file)
            file_entries.append(ConnectedSourceFileEntryDTO(item=_item_to_dto(item), file=file))

        return ConnectedSourceBrowserDTO(
            source=_source_to_dto(self._session, source),
            current_folder=_item_to_dto(current_folder) if current_folder else None,
            breadcrumbs=_folder_breadcrumbs(source, current_folder, self._items),
            folders=[_item_to_dto(item) for item in child_folders],
            file_entries=file_entries,
            files=files,
        )


def _folder_breadcrumbs(
    source: ConnectedSource,
    current_folder: ConnectedSourceItem | None,
    items: ConnectedSourceItemRepository,
) -> list[ConnectedSourceItemDTO]:
    if current_folder is None:
        return []
    by_external_id: list[ConnectedSourceItem] = []
    cursor: ConnectedSourceItem | None = current_folder
    while cursor is not None:
        by_external_id.append(cursor)
        parent_external_id = cursor.parent_external_id
        if not parent_external_id or parent_external_id == source.root_external_id:
            break
        cursor = items.get_by_external_id(source.id, parent_external_id)
        if cursor is not None and cursor.item_type != "folder":
            break
    return [_item_to_dto(item) for item in reversed(by_external_id)]


def _source_to_dto(session: Session, row: ConnectedSource) -> ConnectedSourceDTO:
    return ConnectedSourceDTO(
        id=row.id,
        project_id=row.project_id,
        owner_user_id=row.owner_user_id,
        provider=row.provider,
        display_name=row.display_name,
        status=row.status,
        root_external_id=row.root_external_id,
        root_name=row.root_name,
        scopes=list(row.scopes or []),
        last_sync_at=row.last_sync_at,
        next_sync_at=row.next_sync_at,
        last_error=readable_error(session, row),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _item_to_dto(row: ConnectedSourceItem) -> ConnectedSourceItemDTO:
    return ConnectedSourceItemDTO(
        id=row.id,
        connected_source_id=row.connected_source_id,
        project_id=row.project_id,
        file_id=row.file_id,
        item_type=row.item_type,
        external_id=row.external_id,
        parent_external_id=row.parent_external_id,
        name=row.name,
        display_path=row.display_path,
        provider_mime_type=row.provider_mime_type,
        content_mime_type=row.content_mime_type,
        sync_status=row.sync_status,
        last_error=row.last_error,
        trashed=row.trashed,
        ignored_at=row.ignored_at,
        ignored_by_user_id=row.ignored_by_user_id,
        provider_metadata=row.provider_metadata,
        last_seen_at=row.last_seen_at,
        last_synced_at=row.last_synced_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )
