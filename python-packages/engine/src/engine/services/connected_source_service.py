from __future__ import annotations

import hashlib
import io
import json
import logging
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.connectors import (
    GOOGLE_DRIVE_PROVIDER,
    GOOGLE_DRIVE_SCOPES,
    ChangePosition,
    ConnectorFile,
    ConnectorFolder,
    ConnectorProvider,
    GoogleDriveAccessEndedError,
    GoogleDriveChangesLostError,
    GoogleDriveProvider,
)
from engine.connectors.crypto import decrypt_text, encrypt_text
from engine.models import ConnectedSource, ConnectedSourceItem, File, StoreFile
from engine.names import single_line
from engine.queues import get_queue
from engine.readers import all_files, is_connected_by_reader, sees_whole_source
from engine.repositories import (
    ChatMessageRepository,
    ConnectedSourceItemRepository,
    ConnectedSourceRepository,
    FileAccessRepository,
    FileNoteRepository,
    FileRepository,
    ProjectChangeRepository,
    ProjectMemberRepository,
    StoreFileRepository,
    StoreRepository,
)
from engine.repositories.connected_source_repository import OWNER_LEFT_REASON, PAUSED_STATUS
from engine.services.app_settings_service import AppSettingsService
from engine.services.change_recorder import Actor, ChangeRecorder, FileChange
from engine.services.drive_changes import Reaction, reaction_to
from engine.services.outdated_notes import remove_outdated_notes
from engine.services.connector_access import ConnectorAccessService, StoredAccess
from engine.storage import get_file_storage


log = logging.getLogger(__name__)

_KEYS_PER_JOB = 1000

# A document that people are writing in is not read after every sentence. The regular sync does
# not wait, so this never takes longer than the time between two of those.
_QUIET_AFTER_EDIT = timedelta(minutes=10)

# The place in the change log, in `provider_metadata`.
_CHANGES = "changes"

ALLOWED_CONNECTOR_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".docx",
        ".pptx",
        ".xlsx",
        ".md",
        ".txt",
        ".html",
        ".htm",
        ".adoc",
        ".tex",
        ".csv",
        ".png",
        ".jpg",
        ".jpeg",
        ".tif",
        ".tiff",
        ".bmp",
        ".webp",
    }
)


class ConnectedSourceNotFoundError(LookupError):
    pass


class ConnectedSourceItemNotFoundError(LookupError):
    pass


class ConnectedSourceConfigurationError(RuntimeError):
    pass


class ConnectedSourceOwnerRemovedError(RuntimeError):
    """The source syncs with its owner's stored credentials, and the owner is
    no longer a project member, so syncing is refused (security review S-10)."""


class ConnectedSourceAppOffError(RuntimeError):
    """An admin turned the app off, so nothing syncs until it is on again."""


class ConnectedSourceDisconnectForbiddenError(PermissionError):
    pass


class ConnectedSourceReconnectError(RuntimeError):
    """The source cannot be reconnected by this person or with this Google account."""


class ConnectedSourceSyncError(RuntimeError):
    pass


class DefaultStoreMissingError(RuntimeError):
    pass


@dataclass(frozen=True)
class ConnectedSourceDTO:
    id: UUID
    project_id: UUID
    owner_user_id: UUID
    provider: str
    display_name: str
    status: str
    root_external_id: str | None
    root_name: str | None
    scopes: list[str]
    last_sync_at: datetime | None
    next_sync_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


def can_disconnect(
    source: ConnectedSource | ConnectedSourceDTO, *, user_id: UUID | None, is_project_owner: bool
) -> bool:
    """Disconnecting deletes the synced files and can end the connecting
    person's Google access, so other members cannot do it (D-064)."""
    return is_project_owner or source.owner_user_id == user_id


def can_reconnect(
    source: ConnectedSource | ConnectedSourceDTO, *, user_id: UUID | None, is_project_owner: bool
) -> bool:
    """A source without its person is open to every member, because nobody else keeps it
    in sync. After a failed sync only its person or a project owner can take over."""
    if source.status == PAUSED_STATUS:
        return True
    return source.status == "error" and (is_project_owner or source.owner_user_id == user_id)


def readable_error(session: Session, source: ConnectedSource) -> str | None:
    """An unexpected error can name a file, which only the person who connected the folder may
    see. The messages about a reconnect are written for everyone."""
    if (
        source.last_error is None
        or source.status == PAUSED_STATUS
        or source.last_error == str(GoogleDriveAccessEndedError())
        or is_connected_by_reader(session, source)
    ):
        return source.last_error
    return "The last sync failed."


class ConnectedSourceService:
    def __init__(
        self,
        session: Session,
        *,
        providers: dict[str, ConnectorProvider] | None = None,
    ) -> None:
        self._session = session
        self._sources = ConnectedSourceRepository(session)
        self._items = ConnectedSourceItemRepository(session)
        self._members = ProjectMemberRepository(session)
        self._files = FileRepository(session)
        self._notes = FileNoteRepository(session)
        self._file_access = FileAccessRepository(session)
        self._history = ProjectChangeRepository(session)
        self._chat_messages = ChatMessageRepository(session)
        self._stores = StoreRepository(session)
        self._store_files = StoreFileRepository(session)
        self._storage = get_file_storage()
        self._changes = ChangeRecorder(session)
        self._queue = get_queue()
        self._apps = AppSettingsService(session)
        self._providers = providers or {
            GOOGLE_DRIVE_PROVIDER: GoogleDriveProvider(oauth_client=self._apps.google_drive_client)
        }
        self._access = ConnectorAccessService(session, providers=self._providers)

    def list(self, project_id: UUID) -> list[ConnectedSourceDTO]:
        return [self._to_dto(row) for row in self._sources.list_by_project(project_id)]

    def create_google_drive_source(
        self,
        *,
        project_id: UUID,
        owner_user_id: UUID,
        root_external_id: str,
        root_name: str | None,
        credentials: dict[str, Any],
        account_id: str | None = None,
    ) -> ConnectedSourceDTO:
        root_name = single_line(root_name) if root_name else None
        source = ConnectedSource(
            project_id=project_id,
            owner_user_id=owner_user_id,
            provider=GOOGLE_DRIVE_PROVIDER,
            display_name=root_name or "Google Drive folder",
            status="syncing",
            root_external_id=root_external_id,
            root_name=root_name,
            scopes=list(GOOGLE_DRIVE_SCOPES),
            encrypted_credentials=encrypt_text(json.dumps(credentials)),
            credential_metadata=_credential_metadata(credentials),
            provider_metadata={"account_id": account_id} if account_id else {},
            next_sync_at=datetime.now(timezone.utc),
        )
        self._sources.add(source)
        self._session.commit()
        self._session.refresh(source)
        self._queue.enqueue("connected_source_sync_job", {"connected_source_id": str(source.id)})
        return self._to_dto(source)

    def create_google_drive_sources(
        self,
        *,
        project_id: UUID,
        owner_user_id: UUID,
        folders: list[tuple[str, str | None]],
        credentials: dict[str, Any],
    ) -> list[ConnectedSourceDTO]:
        account_id = self._access.account_id(GOOGLE_DRIVE_PROVIDER, credentials)
        rows: list[ConnectedSourceDTO] = []
        for root_external_id, root_name in folders:
            rows.append(
                self.create_google_drive_source(
                    project_id=project_id,
                    owner_user_id=owner_user_id,
                    root_external_id=root_external_id,
                    root_name=root_name,
                    credentials=credentials,
                    account_id=account_id,
                )
            )
        return rows

    def reconnect_google_drive_source(
        self,
        project_id: UUID,
        source_id: UUID,
        *,
        user_id: UUID,
        is_project_owner: bool,
        credentials: dict[str, Any],
    ) -> ConnectedSourceDTO:
        """Continue a source that stopped syncing, with new Google access. The same folder,
        its files and their notes stay, and the source now belongs to this person."""
        source = self._sources.get(project_id, source_id)
        if source is None:
            raise ConnectedSourceNotFoundError(str(source_id))
        # Google is asked before the row is locked.
        provider = self._providers[source.provider]
        if not provider.can_open_folder(
            credentials=credentials, folder_id=source.root_external_id or ""
        ):
            raise ConnectedSourceReconnectError(
                "This Google account cannot open the folder. Try another account."
            )
        account_id = self._access.account_id(source.provider, credentials)

        source = self._sources.lock(project_id, source_id)
        if source is None:
            raise ConnectedSourceNotFoundError(str(source_id))
        if not can_reconnect(source, user_id=user_id, is_project_owner=is_project_owner):
            raise ConnectedSourceReconnectError("This folder cannot be reconnected right now.")
        previous = self._access.stored_access([source])
        if (
            source.owner_user_id != user_id
            or account_id is None
            or source.provider_metadata.get("account_id") != account_id
        ):
            source.taken_over_at = datetime.now(timezone.utc)
        source.owner_user_id = user_id
        source.encrypted_credentials = encrypt_text(json.dumps(credentials))
        source.credential_metadata = _credential_metadata(credentials)
        source.scopes = list(GOOGLE_DRIVE_SCOPES)
        metadata = {
            k: v for k, v in source.provider_metadata.items() if k not in ("account_id", _CHANGES)
        }
        source.provider_metadata = (
            {**metadata, "account_id": account_id} if account_id else metadata
        )
        source.status = "syncing"
        source.last_error = None
        source.next_sync_at = datetime.now(timezone.utc)
        source.updated_at = datetime.now(timezone.utc)
        self._session.commit()
        self._queue.enqueue("connected_source_sync_job", {"connected_source_id": str(source.id)})
        self._access.release(previous)
        return self._to_dto(source)

    def release_unused_google_drive_access(
        self, *, user_id: UUID, credentials: dict[str, Any]
    ) -> None:
        """End access that was granted but not used to connect a folder. It stays
        while any source uses the same Google account."""
        self._access.release(
            [
                StoredAccess(
                    provider=GOOGLE_DRIVE_PROVIDER,
                    owner_user_id=user_id,
                    account_id=None,
                    encrypted_credentials=encrypt_text(json.dumps(credentials)),
                )
            ]
        )

    def enqueue_sync(self, project_id: UUID, source_id: UUID) -> ConnectedSourceDTO:
        source = self._sources.get(project_id, source_id)
        if source is None:
            raise ConnectedSourceNotFoundError(str(source_id))
        if not self._can_use_access(source):
            self._pause_for_owner_removal(source)
            raise ConnectedSourceOwnerRemovedError(OWNER_LEFT_REASON)
        if not self._apps.google_drive_is_on():
            raise ConnectedSourceAppOffError("Google Drive is turned off, so nothing syncs.")
        source.status = "syncing"
        source.last_error = None
        source.updated_at = datetime.now(timezone.utc)
        self._queue.enqueue("connected_source_sync_job", {"connected_source_id": str(source.id)})
        self._session.commit()
        return self._to_dto(source)

    def disconnect(
        self, project_id: UUID, source_id: UUID, *, actor: Actor, is_project_owner: bool
    ) -> None:
        source = self._sources.get(project_id, source_id)
        if source is None:
            raise ConnectedSourceNotFoundError(str(source_id))
        if not can_disconnect(source, user_id=actor.user_id, is_project_owner=is_project_owner):
            raise ConnectedSourceDisconnectForbiddenError(
                "Only a project owner or the person who connected this source can disconnect it."
            )
        access = self._access.stored_access([source])
        with all_files(self._session):
            keys = self._delete_files(source)
            self._sources.delete(source)
            self._session.flush()
            # Before the commit, so a queue that is down stops the deletion instead of
            # leaving the stored files behind. The job waits for the commit.
            for start in range(0, len(keys), _KEYS_PER_JOB):
                self._queue.enqueue(
                    "delete_source_files_job",
                    {
                        "project_id": str(project_id),
                        "connected_source_id": str(source_id),
                        "keys": keys[start : start + _KEYS_PER_JOB],
                    },
                )
            self._session.commit()
        self._access.release(access)

    def _delete_files(self, source: ConnectedSource) -> list[str]:
        """Everything saved from the source: files, notes, history and the excerpts in chats.
        It can be connected again, so nothing is kept. Returns the keys of the stored files."""
        files = [
            file
            for item in self._items.list_by_source(source.id)
            if item.file_id and (file := self._files.get_by_id(item.file_id)) is not None
        ]
        if not files:
            return []
        ids = [file.id for file in files]
        keys = [file.storage_key for file in files]
        keys += self._history.version_keys_of(source.project_id, ids)

        names = {file.filename for file in files}
        self._chat_messages.forget_sources(source.project_id, ids, names)
        self._history.forget_files(source.project_id, ids)
        self._files.delete_many(ids)
        return keys

    def ignore_item(
        self,
        *,
        project_id: UUID,
        source_id: UUID,
        item_id: UUID,
        actor: Actor,
    ) -> None:
        source = self._sources.get(project_id, source_id)
        if source is None:
            raise ConnectedSourceNotFoundError(str(source_id))
        item = self._items.get(project_id, source_id, item_id)
        if item is None or item.sync_status == "deleted" or item.trashed:
            raise ConnectedSourceItemNotFoundError(str(item_id))
        self._raise_if_folder_hidden(source, item)
        affected = self._item_and_descendants(source, item)
        with all_files(self._session):
            everything = self._item_and_descendants(source, item)
        if _file_count(everything) > _file_count(affected):
            # Some files in this folder are not theirs to leave out, so the folder stays.
            affected = [row for row in affected if row.item_type != "folder"]
        now = datetime.now(timezone.utc)
        changes: list[FileChange] = []
        for affected_item in affected:
            affected_item.ignored_at = now
            affected_item.ignored_by_user_id = actor.user_id
            affected_item.sync_status = "ignored"
            affected_item.last_error = None
            if affected_item.file_id:
                self._archive_file(affected_item.file_id, now, changes)
        self._changes.record(project_id, actor, *changes)
        self._session.commit()

    def restore_item(
        self,
        *,
        project_id: UUID,
        source_id: UUID,
        item_id: UUID,
        actor: Actor,
    ) -> None:
        source = self._sources.get(project_id, source_id)
        if source is None:
            raise ConnectedSourceNotFoundError(str(source_id))
        item = self._items.get(project_id, source_id, item_id)
        if item is None or item.sync_status == "deleted" or item.trashed:
            raise ConnectedSourceItemNotFoundError(str(item_id))
        self._raise_if_folder_hidden(source, item)
        changes: list[FileChange] = []
        # All of a folder comes back. Who can see each file does not change.
        with all_files(self._session):
            for affected_item in self._item_and_descendants(source, item):
                affected_item.ignored_at = None
                affected_item.ignored_by_user_id = None
                affected_item.sync_status = "synced"
                affected_item.last_error = None
                if affected_item.file_id:
                    file_row = self._files.get_by_id(affected_item.file_id)
                    if file_row is not None and file_row.archived_at is not None:
                        file_row.archived_at = None
                        changes.append(FileChange(file_row.id, file_row.filename, "unarchived"))
        self._changes.record(project_id, actor, *changes)
        self._session.commit()

    def _raise_if_folder_hidden(self, source: ConnectedSource, item: ConnectedSourceItem) -> None:
        if (
            item.item_type == "folder"
            and not sees_whole_source(self._session, source)
            and item.external_id not in self._items.folders_with_files(source.id)
        ):
            raise ConnectedSourceItemNotFoundError(str(item.id))

    def enqueue_due_sources(self) -> int:
        """Also sources whose last sync failed, because the queue gives up after some tries.
        Their next sync time is a whole interval later, so the two never overlap."""
        now = datetime.now(timezone.utc)
        # Sources paused before Tride forgot credentials on removal.
        for source in self._sources.list_paused_with_access():
            self._pause_for_owner_removal(source)
        # Their sync time stays, so they sync soon after the app is on again.
        if not self._apps.google_drive_is_on():
            return 0
        due = self._sources.list_due(now)
        for source in due:
            self._queue.enqueue(
                "connected_source_sync_job", {"connected_source_id": str(source.id)}
            )
            source.next_sync_at = now + self._sync_interval()
            # Restarts the wait for an interrupted sync, so the next check skips it.
            source.updated_at = now
        # A sync reads the sharing lists too.
        syncing = {source.id for source in due}
        for source in self._sources.list_access_due(now):
            if source.id not in syncing:
                self._queue.enqueue(
                    "connected_source_access_job", {"connected_source_id": str(source.id)}
                )
        for source in self._sources.list_with_change_log():
            if source.id not in syncing:
                self._queue.enqueue(
                    "connected_source_changes_job", {"connected_source_id": str(source.id)}
                )
        self._session.commit()
        return len(due)

    def check_changes(self, connected_source_id: UUID) -> None:
        """Ask Google what changed since the last look, and start a sync if it matters for this
        folder. Whatever this misses, the regular sync finds."""
        source = self._sources.get_by_id(connected_source_id)
        if (
            source is None
            or source.status != "active"
            or not self._can_use_access(source)
            or not self._apps.google_drive_is_on()
            or _CHANGES not in source.provider_metadata
        ):
            return
        project_id, used = source.project_id, source.encrypted_credentials
        provider = self._providers[source.provider]
        saved = source.provider_metadata[_CHANGES]
        position = ChangePosition(saved["token"], saved.get("drive_id"))
        known_ids = {i.external_id for i in self._items.list_by_source(source.id) if i.file_id}
        before = json.loads(decrypt_text(used))
        # No transaction stays open while Google answers.
        self._session.commit()
        error: str | None = None
        lost = False
        try:
            credentials, changes, end = provider.list_changes(
                credentials=before, position=position, known_ids=known_ids
            )
        except GoogleDriveAccessEndedError as exc:
            error = str(exc)
        except GoogleDriveChangesLostError:
            log.warning("the change log of source=%s starts again", connected_source_id)
            lost = True
        except Exception:
            log.warning(
                "could not read the changes of source=%s", connected_source_id, exc_info=True
            )
            return

        source = self._sources.lock(project_id, connected_source_id)
        # A sync or a reconnect that came in between knows more.
        if (
            source is None
            or source.status != "active"
            or source.encrypted_credentials != used
            or source.provider_metadata.get(_CHANGES) != saved
        ):
            self._session.rollback()
            return
        now = datetime.now(timezone.utc)
        if error:
            source.status = "error"
            source.last_error = error
            source.updated_at = now
            self._session.commit()
            return
        if lost:
            # The next regular sync saves a new place.
            source.provider_metadata = {
                k: v for k, v in source.provider_metadata.items() if k != _CHANGES
            }
            self._session.commit()
            return
        if credentials != before:
            source.encrypted_credentials = encrypt_text(json.dumps(credentials))
            source.credential_metadata = _credential_metadata(credentials)

        if changes is None:
            reaction = Reaction.SYNC_NOW
        elif changes:
            reaction = reaction_to(
                changes,
                root_external_id=source.root_external_id or "",
                items={i.external_id: i for i in self._items.list_by_source(source.id)},
                saved_access=self._file_access.list_by_file,
            )
        else:
            reaction = Reaction.NOTHING
        edited_at = saved.get("edited_at")
        if reaction == Reaction.SYNC_WHEN_QUIET:
            edited_at = now.isoformat()
        elif edited_at and now - datetime.fromisoformat(edited_at) >= _QUIET_AFTER_EDIT:
            reaction = Reaction.SYNC_NOW
        if reaction == Reaction.SYNC_NOW:
            # The place stays, so a sync that fails does not lose the changes. A finished sync
            # saves a newer one.
            source.status = "syncing"
            source.updated_at = now
            self._queue.enqueue(
                "connected_source_sync_job", {"connected_source_id": str(source.id)}
            )
        else:
            source.provider_metadata = {
                **source.provider_metadata,
                _CHANGES: _saved_position(end, edited_at=edited_at),
            }
        self._session.commit()

    def _change_position(
        self, provider: ConnectorProvider, source: ConnectedSource, credentials: dict[str, Any]
    ) -> tuple[dict[str, Any], ChangePosition | None]:
        """Taken before the folder is listed, so nothing falls between the two. A folder whose
        change log cannot be read still syncs, only not as soon."""
        try:
            return provider.change_position(
                credentials=credentials, root_external_id=source.root_external_id or ""
            )
        except GoogleDriveAccessEndedError:
            raise
        except Exception:
            log.warning("no change log for source=%s", source.id, exc_info=True)
            return credentials, None

    def check_access(self, connected_source_id: UUID) -> None:
        """Read again who can open each file, without syncing the files. If Google does not
        answer, the saved lists and the time of the last check stay as they are."""
        source = self._sources.get_by_id(connected_source_id)
        if (
            source is None
            or source.status != "active"
            or not self._can_use_access(source)
            or not self._apps.google_drive_is_on()
        ):
            return
        project_id, root, used = (
            source.project_id,
            source.root_external_id,
            source.encrypted_credentials,
        )
        provider = self._providers[source.provider]
        # Listing a large folder takes a while, so no transaction stays open meanwhile.
        self._session.commit()
        error: str | None = None
        files: list[ConnectorFile] = []
        try:
            credentials, _, files = provider.list_items(
                credentials=json.loads(decrypt_text(used)), root_external_id=root
            )
        except GoogleDriveAccessEndedError as exc:
            error = str(exc)
        except Exception:
            log.warning(
                "could not read who can open files of source=%s", connected_source_id, exc_info=True
            )
            return

        source = self._sources.lock(project_id, connected_source_id)
        # A sync or a reconnect that came in between has newer lists.
        if source is None or source.status != "active" or source.encrypted_credentials != used:
            self._session.rollback()
            return
        now = datetime.now(timezone.utc)
        if error:
            source.status = "error"
            source.last_error = error
            source.updated_at = now
            self._session.commit()
            return
        by_external_id = {file.external_id: file for file in files}
        for item in self._items.list_by_source(source.id):
            file = self._files.get_by_id(item.file_id) if item.file_id else None
            if file is not None:
                # No longer listed means that this account cannot open it here any more.
                self._save_access(file, by_external_id.get(item.external_id), now)
        source.encrypted_credentials = encrypt_text(json.dumps(credentials))
        source.credential_metadata = _credential_metadata(credentials)
        source.access_checked_at = now
        self._session.commit()

    def _save_access(self, file: File, connector_file: ConnectorFile | None, now: datetime) -> None:
        entries = connector_file.access if connector_file else None
        self._file_access.replace(file.id, entries or ())
        file.access_checked_at = now

    def _owner_is_member(self, source: ConnectedSource) -> bool:
        return self._members.find(source.project_id, source.owner_user_id) is not None

    def _can_use_access(self, source: ConnectedSource) -> bool:
        """False once the person who connected the source left. If they rejoin, they
        reconnect the folder, because Tride no longer has their credentials."""
        return bool(source.encrypted_credentials) and self._owner_is_member(source)

    def _pause_for_owner_removal(self, source: ConnectedSource) -> None:
        access = self._access.stored_access([source])
        source.status = PAUSED_STATUS
        source.last_error = OWNER_LEFT_REASON
        source.encrypted_credentials = None
        source.credential_metadata = {}
        source.updated_at = datetime.now(timezone.utc)
        self._session.commit()
        self._access.release(access)

    def sync_source(self, connected_source_id: UUID) -> ConnectedSourceDTO:
        source = self._sources.get_by_id(connected_source_id)
        if source is None:
            raise ConnectedSourceNotFoundError(str(connected_source_id))
        provider = self._providers.get(source.provider)
        if provider is None:
            raise ConnectedSourceConfigurationError(
                f"unsupported connector provider: {source.provider}"
            )
        if not source.root_external_id:
            raise ConnectedSourceConfigurationError("connected source has no root item")
        if not self._can_use_access(source):
            # Covers owners removed before pausing on removal existed, and
            # jobs queued before the removal. Never sync with their credentials.
            self._pause_for_owner_removal(source)
            return self._to_dto(source)
        if not self._apps.google_drive_is_on():
            # Queued before the app was turned off.
            if source.status == "syncing":
                source.status = "active"
                source.next_sync_at = datetime.now(timezone.utc)
                self._session.commit()
            return self._to_dto(source)

        now = datetime.now(timezone.utc)
        source.status = "syncing"
        source.updated_at = now
        self._session.commit()

        # Recorded together at the end. Recording locks the project's change
        # sequence, which must not be held while files download.
        changes: list[FileChange] = []
        try:
            credentials = json.loads(decrypt_text(source.encrypted_credentials))
            credentials, position = self._change_position(provider, source, credentials)
            credentials, connector_folders, connector_files = provider.list_items(
                credentials=credentials,
                root_external_id=source.root_external_id,
            )
            self._raise_if_source_removed(source)
            source.encrypted_credentials = encrypt_text(json.dumps(credentials))
            source.credential_metadata = _credential_metadata(credentials)
            if not source.provider_metadata.get("account_id"):
                account_id = self._access.account_id(source.provider, credentials)
                if account_id:
                    source.provider_metadata = {
                        **source.provider_metadata,
                        "account_id": account_id,
                    }
            seen_external_ids: set[str] = set()
            ignored_file_external_ids, ignored_folder_external_ids = self._ignored_external_ids(
                source
            )

            for connector_folder in connector_folders:
                self._raise_if_source_removed(source)
                seen_external_ids.add(connector_folder.external_id)
                item = self._items.get_by_external_id(
                    source.id,
                    connector_folder.external_id,
                )
                is_ignored = (
                    connector_folder.external_id in ignored_folder_external_ids
                    or connector_folder.parent_external_id in ignored_folder_external_ids
                    or (item is not None and item.ignored_at is not None)
                )
                if is_ignored:
                    ignored_folder_external_ids.add(connector_folder.external_id)
                    self._sync_ignored_folder(
                        source=source,
                        connector_folder=connector_folder,
                        now=now,
                        existing_item=item,
                    )
                    continue
                self._sync_folder(
                    source=source,
                    connector_folder=connector_folder,
                    now=now,
                )

            for connector_file in connector_files:
                self._raise_if_source_removed(source)
                seen_external_ids.add(connector_file.external_id)
                item = self._items.get_by_external_id(source.id, connector_file.external_id)
                is_ignored = (
                    connector_file.external_id in ignored_file_external_ids
                    or connector_file.parent_external_id in ignored_folder_external_ids
                    or (item is not None and item.ignored_at is not None)
                )
                if is_ignored:
                    self._sync_ignored_file(
                        source=source,
                        connector_file=connector_file,
                        now=now,
                        existing_item=item,
                        changes=changes,
                    )
                    # It can be restored before the next check.
                    file = self._files.get_by_id(item.file_id) if item and item.file_id else None
                    if file is not None:
                        self._save_access(file, connector_file, now)
                    continue
                store_file_id = self._sync_file(
                    source=source,
                    connector_file=connector_file,
                    provider=provider,
                    credentials=credentials,
                    now=now,
                    changes=changes,
                )
                if store_file_id is not None:
                    self._queue.enqueue_with(
                        self._session, "ingest_job", {"store_file_id": str(store_file_id)}
                    )
                item = self._items.get_by_external_id(source.id, connector_file.external_id)
                file = self._files.get_by_id(item.file_id) if item and item.file_id else None
                if file is not None:
                    self._save_access(file, connector_file, now)
                latest = json.loads(decrypt_text(source.encrypted_credentials))
                if latest != credentials:
                    credentials = latest

            self._raise_if_source_removed(source)
            self._archive_missing_items(source, seen_external_ids, now, changes)
            source.credential_metadata = _credential_metadata(credentials)
            source.status = "active"
            if position is not None:
                source.provider_metadata = {
                    **source.provider_metadata,
                    _CHANGES: _saved_position(position),
                }
            source.last_sync_at = now
            source.access_checked_at = now
            source.next_sync_at = now + self._sync_interval()
            source.last_error = None
            source.updated_at = now
            self._changes.record(source.project_id, Actor.sync(source.provider), *changes)
            self._session.commit()
        except ConnectedSourceNotFoundError:
            self._session.rollback()
            raise
        except Exception as exc:
            self._session.rollback()
            if not self._sources.exists(connected_source_id):
                raise ConnectedSourceNotFoundError(str(connected_source_id)) from exc
            source = self._sources.get_by_id(connected_source_id)
            if source is not None and not self._can_use_access(source):
                # The person left during the sync, which also ends their Google access.
                self._pause_for_owner_removal(source)
                return self._to_dto(source)
            if source is not None:
                source.status = "error"
                source.last_error = str(exc)[:1000]
                source.next_sync_at = datetime.now(timezone.utc) + self._sync_interval()
                source.updated_at = datetime.now(timezone.utc)
                self._session.commit()
            raise ConnectedSourceSyncError(str(exc)) from exc

        return self._to_dto(source)

    def _raise_if_source_removed(self, source: ConnectedSource) -> None:
        """Stop a running sync when the source was disconnected or the person who
        connected it left, so it cannot store their credentials again."""
        if not self._sources.exists(source.id) or not self._owner_is_member(source):
            raise ConnectedSourceNotFoundError(str(source.id))

    def _sync_ignored_folder(
        self,
        *,
        source: ConnectedSource,
        connector_folder: ConnectorFolder,
        now: datetime,
        existing_item: ConnectedSourceItem | None,
    ) -> None:
        item = existing_item
        if item is None:
            item = ConnectedSourceItem(
                connected_source_id=source.id,
                project_id=source.project_id,
                item_type="folder",
                external_id=connector_folder.external_id,
                parent_external_id=connector_folder.parent_external_id,
                name=connector_folder.name,
                display_path=connector_folder.display_path,
                provider_mime_type=connector_folder.provider_mime_type,
                sync_status="ignored",
                trashed=connector_folder.trashed,
                ignored_at=now,
                provider_metadata=connector_folder.provider_metadata,
                last_seen_at=now,
            )
            self._items.add(item)
        item.item_type = "folder"
        item.file_id = None
        item.parent_external_id = connector_folder.parent_external_id
        item.name = connector_folder.name
        item.display_path = connector_folder.display_path
        item.provider_mime_type = connector_folder.provider_mime_type
        item.content_mime_type = None
        item.version = None
        item.checksum = None
        item.external_modified_at = None
        item.sync_status = "ignored"
        item.last_error = None
        item.trashed = connector_folder.trashed
        item.provider_metadata = connector_folder.provider_metadata
        item.last_seen_at = now

    def _sync_ignored_file(
        self,
        *,
        source: ConnectedSource,
        connector_file: ConnectorFile,
        now: datetime,
        existing_item: ConnectedSourceItem | None,
        changes: list[FileChange],
    ) -> None:
        item = existing_item
        if item is None:
            item = ConnectedSourceItem(
                connected_source_id=source.id,
                project_id=source.project_id,
                item_type="file",
                external_id=connector_file.external_id,
                parent_external_id=connector_file.parent_external_id,
                name=connector_file.name,
                display_path=connector_file.display_path,
                provider_mime_type=connector_file.provider_mime_type,
                content_mime_type=connector_file.content_mime_type,
                version=connector_file.version,
                checksum=connector_file.checksum,
                external_modified_at=connector_file.external_modified_at,
                sync_status="ignored",
                trashed=connector_file.trashed,
                ignored_at=now,
                provider_metadata=connector_file.provider_metadata,
                last_seen_at=now,
            )
            self._items.add(item)
        else:
            item.item_type = "file"
        self._update_item_metadata(item, connector_file, now)
        item.sync_status = "ignored"
        if item.file_id:
            self._archive_file(item.file_id, now, changes)

    def _sync_folder(
        self,
        *,
        source: ConnectedSource,
        connector_folder: ConnectorFolder,
        now: datetime,
    ) -> None:
        item = self._items.get_by_external_id(source.id, connector_folder.external_id)
        if item is None:
            item = ConnectedSourceItem(
                connected_source_id=source.id,
                project_id=source.project_id,
                item_type="folder",
                external_id=connector_folder.external_id,
                parent_external_id=connector_folder.parent_external_id,
                name=connector_folder.name,
                display_path=connector_folder.display_path,
                provider_mime_type=connector_folder.provider_mime_type,
                sync_status="synced",
                trashed=connector_folder.trashed,
                provider_metadata=connector_folder.provider_metadata,
                last_seen_at=now,
                last_synced_at=now,
            )
            self._items.add(item)
            return
        item.item_type = "folder"
        item.file_id = None
        item.parent_external_id = connector_folder.parent_external_id
        item.name = connector_folder.name
        item.display_path = connector_folder.display_path
        item.provider_mime_type = connector_folder.provider_mime_type
        item.content_mime_type = None
        item.version = None
        item.checksum = None
        item.external_modified_at = None
        item.sync_status = "synced"
        item.last_error = None
        item.trashed = connector_folder.trashed
        item.provider_metadata = connector_folder.provider_metadata
        item.last_seen_at = now
        item.last_synced_at = now

    def _sync_file(
        self,
        *,
        source: ConnectedSource,
        connector_file: ConnectorFile,
        provider: ConnectorProvider,
        credentials: dict[str, Any],
        now: datetime,
        changes: list[FileChange],
    ) -> UUID | None:
        item = self._items.get_by_external_id(source.id, connector_file.external_id)
        if item is None:
            item = ConnectedSourceItem(
                connected_source_id=source.id,
                project_id=source.project_id,
                item_type="file",
                external_id=connector_file.external_id,
                parent_external_id=connector_file.parent_external_id,
                name=connector_file.name,
                display_path=connector_file.display_path,
                provider_mime_type=connector_file.provider_mime_type,
                content_mime_type=connector_file.content_mime_type,
                version=connector_file.version,
                checksum=connector_file.checksum,
                external_modified_at=connector_file.external_modified_at,
                sync_status="pending",
                trashed=connector_file.trashed,
                provider_metadata=connector_file.provider_metadata,
                last_seen_at=now,
            )
            self._items.add(item)
        else:
            item.item_type = "file"

        existing_file = self._files.get_by_id(item.file_id) if item.file_id else None
        unchanged = (
            existing_file is not None
            and item.version == connector_file.version
            and item.checksum == connector_file.checksum
            and item.external_modified_at == connector_file.external_modified_at
            and item.sync_status == "synced"
        )

        # A Google document is exported again after any change, also to its sharing, and
        # two exports of the same text can differ. Only an edit moves this date.
        edited = (
            connector_file.external_modified_at is None
            or item.external_modified_at != connector_file.external_modified_at
        )
        self._update_item_metadata(item, connector_file, now)
        item.ignored_at = None
        item.ignored_by_user_id = None
        if unchanged:
            self._keep_file(existing_file, connector_file, changes)
            return None

        if _unsupported(connector_file.name):
            item.sync_status = "unsupported"
            item.last_error = "unsupported file type"
            return None

        credentials, downloaded = provider.download(
            credentials=credentials,
            file=connector_file,
        )
        self._raise_if_source_removed(source)
        source.encrypted_credentials = encrypt_text(json.dumps(credentials))

        # Google gives a file a new version for a lot more than edits, for example when it is
        # shared. Reading it again costs model requests, so the content decides.
        if existing_file is not None and self._is_read_already(existing_file, downloaded.content):
            self._keep_file(existing_file, connector_file, changes)
            item.sync_status = "synced"
            item.last_error = None
            item.last_synced_at = now
            return None

        store = self._stores.get_default_for_project(source.project_id)
        if store is None:
            raise DefaultStoreMissingError(str(source.project_id))

        sha = hashlib.sha256(downloaded.content).hexdigest()
        filename = _safe_filename(connector_file.name)
        if existing_file is None:
            file_id = uuid4()
            storage_key = f"{source.project_id}/{file_id}"
            self._storage.put(storage_key, downloaded.content, downloaded.mime_type)
            existing_file = File(
                id=file_id,
                project_id=source.project_id,
                folder_id=None,
                folder_path=connector_file.display_path,
                filename=filename,
                mime_type=downloaded.mime_type,
                byte_size=len(downloaded.content),
                sha256=sha,
                storage_key=storage_key,
                source_type="connector",
                source_provider=source.provider,
                external_id=connector_file.external_id,
            )
            self._files.add(existing_file)
            self._session.flush()
            item.file_id = existing_file.id
            changes.append(FileChange(file_id, filename, "synced", after_sha256=sha))
        else:
            changes.extend(_location_changes(existing_file, connector_file))
            new_content = existing_file.sha256 != sha
            if new_content:
                changes.append(
                    FileChange(
                        existing_file.id,
                        filename,
                        "synced",
                        before_sha256=existing_file.sha256,
                        after_sha256=sha,
                    )
                )
            self._storage.put(existing_file.storage_key, downloaded.content, downloaded.mime_type)
            existing_file.folder_path = connector_file.display_path
            existing_file.filename = filename
            existing_file.mime_type = downloaded.mime_type
            existing_file.sha256 = sha
            existing_file.byte_size = len(downloaded.content)
            existing_file.archived_at = None
            if new_content and edited:
                changes.extend(remove_outdated_notes(self._notes, existing_file))
            self._store_files.delete_all_for_file(source.project_id, existing_file.id)
            self._session.flush()

        store_file = StoreFile(
            project_id=source.project_id,
            store_id=store.id,
            file_id=existing_file.id,
            attributes={
                "source_provider": source.provider,
                "connected_source_id": str(source.id),
                "external_id": connector_file.external_id,
                "display_path": connector_file.display_path,
            },
            chunking_strategy={},
            status="in_progress",
        )
        self._store_files.add(store_file)
        item.sync_status = "synced"
        item.last_error = None
        item.last_synced_at = now
        self._session.flush()
        return store_file.id

    @staticmethod
    def _keep_file(file: File, connector_file: ConnectorFile, changes: list[FileChange]) -> None:
        """Its text stays, only the name or the place can be new."""
        changes.extend(_location_changes(file, connector_file))
        file.filename = _safe_filename(connector_file.name)
        file.mime_type = connector_file.content_mime_type
        file.folder_path = connector_file.display_path
        file.archived_at = None

    def _is_read_already(self, file: File, content: bytes) -> bool:
        read = self._store_files.list_by_file(file.project_id, file.id)
        if not read or any(row.status == "failed" for row in read):
            return False
        if file.sha256 == hashlib.sha256(content).hexdigest():
            return True
        try:
            saved = self._storage.get(file.storage_key)
        except Exception:
            log.warning("could not compare file=%s with its saved copy", file.id, exc_info=True)
            return False
        parts = _zip_parts(content)
        return parts is not None and parts == _zip_parts(saved)

    def _archive_missing_items(
        self,
        source: ConnectedSource,
        seen_external_ids: set[str],
        now: datetime,
        changes: list[FileChange],
    ) -> None:
        for item in self._items.list_by_source(source.id):
            if item.external_id in seen_external_ids:
                continue
            item.sync_status = "deleted"
            item.trashed = True
            if item.file_id:
                self._archive_file(item.file_id, now, changes)
                file = self._files.get_by_id(item.file_id)
                if file is not None:
                    self._save_access(file, None, now)

    def _archive_file(self, file_id: UUID, now: datetime, changes: list[FileChange]) -> None:
        file_row = self._files.get_by_id(file_id)
        if file_row is not None and file_row.archived_at is None:
            file_row.archived_at = now
            changes.append(FileChange(file_row.id, file_row.filename, "archived"))

    def _item_and_descendants(
        self,
        source: ConnectedSource,
        item: ConnectedSourceItem,
    ) -> list[ConnectedSourceItem]:
        if item.item_type != "folder":
            return [item]
        rows = self._items.list_by_source(source.id)
        by_parent: dict[str | None, list[ConnectedSourceItem]] = {}
        for row in rows:
            by_parent.setdefault(row.parent_external_id, []).append(row)
        out: list[ConnectedSourceItem] = []
        stack = [item]
        while stack:
            cursor = stack.pop()
            out.append(cursor)
            stack.extend(by_parent.get(cursor.external_id, []))
        return out

    def _ignored_external_ids(self, source: ConnectedSource) -> tuple[set[str], set[str]]:
        ignored_files: set[str] = set()
        ignored_folders: set[str] = set()
        for item in self._items.list_by_source(source.id):
            if item.ignored_at is None:
                continue
            if item.item_type == "folder":
                ignored_folders.add(item.external_id)
            else:
                ignored_files.add(item.external_id)
        return ignored_files, ignored_folders

    @staticmethod
    def _update_item_metadata(
        item: ConnectedSourceItem,
        connector_file: ConnectorFile,
        now: datetime,
    ) -> None:
        item.parent_external_id = connector_file.parent_external_id
        item.name = connector_file.name
        item.display_path = connector_file.display_path
        item.provider_mime_type = connector_file.provider_mime_type
        item.content_mime_type = connector_file.content_mime_type
        item.version = connector_file.version
        item.checksum = connector_file.checksum
        item.external_modified_at = connector_file.external_modified_at
        item.trashed = connector_file.trashed
        item.provider_metadata = connector_file.provider_metadata
        item.last_seen_at = now
        item.last_error = None

    def _to_dto(self, row: ConnectedSource) -> ConnectedSourceDTO:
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
            last_error=readable_error(self._session, row),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _sync_interval() -> timedelta:
        return timedelta(minutes=get_settings().google_drive_sync_interval_minutes)


def _zip_parts(content: bytes) -> dict[str, tuple[int, int]] | None:
    """Checksum and size of every part of an Office file, or None for other files. Google
    writes the current time into each export, so two exports of the same text never match."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            return {part.filename: (part.CRC, part.file_size) for part in archive.infolist()}
    except (zipfile.BadZipFile, ValueError, NotImplementedError):
        return None


def _saved_position(position: ChangePosition, *, edited_at: str | None = None) -> dict[str, Any]:
    saved = {"token": position.token, "drive_id": position.drive_id, "edited_at": edited_at}
    return {key: value for key, value in saved.items() if value is not None}


def _credential_metadata(credentials: dict[str, Any]) -> dict[str, Any]:
    return {
        "token_type": credentials.get("token_type"),
        "expires_at": credentials.get("expires_at"),
        "has_refresh_token": bool(credentials.get("refresh_token")),
    }


def _unsupported(filename: str) -> bool:
    return Path(filename).suffix.lower() not in ALLOWED_CONNECTOR_EXTENSIONS


def _location_changes(file: File, connector_file: ConnectorFile) -> list[FileChange]:
    """What a sync is about to change about a file besides its content."""
    changes: list[FileChange] = []
    filename = _safe_filename(connector_file.name)
    if file.filename != filename:
        changes.append(
            FileChange(
                file.id, filename, "renamed", details={"from": file.filename, "to": filename}
            )
        )
    if file.folder_path != connector_file.display_path:
        changes.append(
            FileChange(
                file.id,
                filename,
                "moved",
                details={"from": file.folder_path, "to": connector_file.display_path},
            )
        )
    if file.archived_at is not None:
        changes.append(FileChange(file.id, filename, "unarchived"))
    return changes


def _safe_filename(filename: str) -> str:
    cleaned = filename.replace("/", "_").replace("\\", "_").replace("\x00", "")
    return cleaned[:512] or "untitled"


def _file_count(items: list[ConnectedSourceItem]) -> int:
    return sum(item.file_id is not None for item in items)
