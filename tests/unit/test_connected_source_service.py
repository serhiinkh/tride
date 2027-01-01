from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from engine.connectors.base import ConnectorFile, ConnectorFolder, DownloadedConnectorFile
from engine.connectors.crypto import encrypt_text
from engine.services.change_recorder import Actor
from engine.services.connected_source_service import (
    ConnectedSourceNotFoundError,
    ConnectedSourceService,
)

pytestmark = pytest.mark.usefixtures("google_drive_on")


def test_sync_source_creates_connector_file_and_queues_ingestion() -> None:
    project_id = uuid4()
    source_id = uuid4()
    now = datetime(2026, 5, 24, tzinfo=timezone.utc)
    source = SimpleNamespace(
        id=source_id,
        project_id=project_id,
        owner_user_id=uuid4(),
        provider="google_drive",
        display_name="Drive docs",
        status="active",
        root_external_id="folder-1",
        root_name="Drive docs",
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
        encrypted_credentials=encrypt_text(json.dumps({"access_token": "old"})),
        credential_metadata={},
        provider_metadata={},
        last_sync_at=None,
        next_sync_at=None,
        last_error=None,
        created_at=now,
        updated_at=now,
    )
    queue = FakeQueue()
    files = FakeFileRepository()
    store_files = FakeStoreFileRepository()
    items = FakeConnectedSourceItemRepository()
    service = ConnectedSourceService(
        FakeSession(),
        providers={"google_drive": FakeProvider()},
    )
    service._sources = FakeConnectedSourceRepository(source)  # noqa: SLF001
    service._items = items  # noqa: SLF001
    service._members = OwnerIsMember()  # noqa: SLF001
    service._changes = FakeRecorder()  # noqa: SLF001
    service._files = files  # noqa: SLF001
    service._stores = FakeStoreRepository()  # noqa: SLF001
    service._store_files = store_files  # noqa: SLF001
    service._file_access = FakeFileAccess()  # noqa: SLF001
    service._storage = FakeStorage()  # noqa: SLF001
    service._queue = queue  # noqa: SLF001

    dto = service.sync_source(source_id)

    assert dto.status == "active"
    assert dto.last_error is None
    assert [(a.via, c.action, c.filename) for a, c in service._changes.recorded] == [  # noqa: SLF001
        ("sync", "synced", "Plan.md")
    ]
    assert len(files.added) == 1
    file_row = files.added[0]
    assert file_row.source_type == "connector"
    assert file_row.source_provider == "google_drive"
    assert file_row.external_id == "doc-1"
    assert file_row.filename == "Plan.md"
    assert len(store_files.added) == 1
    assert items.added[0].item_type == "folder"
    assert items.added[0].sync_status == "synced"
    assert items.added[1].item_type == "file"
    assert items.added[1].sync_status == "synced"
    assert queue.enqueued == [("ingest_job", {"store_file_id": str(store_files.added[0].id)})]


def _source(project_id: UUID) -> SimpleNamespace:
    now = datetime(2026, 5, 24, tzinfo=timezone.utc)
    return SimpleNamespace(
        id=uuid4(),
        project_id=project_id,
        owner_user_id=uuid4(),
        provider="google_drive",
        display_name="Drive docs",
        status="active",
        root_external_id="folder-1",
        root_name="Drive docs",
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
        encrypted_credentials=encrypt_text(json.dumps({"access_token": "old"})),
        credential_metadata={},
        provider_metadata={},
        last_sync_at=None,
        next_sync_at=None,
        last_error=None,
        created_at=now,
        updated_at=now,
    )


def test_ignore_folder_marks_descendants_and_archives_linked_files() -> None:
    project_id = uuid4()
    source = _source(project_id=project_id)
    user_id = uuid4()
    file_id = uuid4()
    folder = SimpleNamespace(
        id=uuid4(),
        connected_source_id=source.id,
        project_id=project_id,
        file_id=None,
        item_type="folder",
        external_id="folder-2",
        parent_external_id=source.root_external_id,
        sync_status="synced",
        last_error=None,
        trashed=False,
        ignored_at=None,
        ignored_by_user_id=None,
    )
    child = SimpleNamespace(
        id=uuid4(),
        connected_source_id=source.id,
        project_id=project_id,
        file_id=file_id,
        item_type="file",
        external_id="doc-1",
        parent_external_id="folder-2",
        sync_status="synced",
        last_error="old error",
        trashed=False,
        ignored_at=None,
        ignored_by_user_id=None,
    )
    file_row = SimpleNamespace(id=file_id, filename="Plan.md", archived_at=None)
    service = ConnectedSourceService(FakeSession(), providers={"google_drive": FakeProvider()})
    service._sources = FakeConnectedSourceRepository(source)  # noqa: SLF001
    service._items = FakeConnectedSourceItemRepository([folder, child])  # noqa: SLF001
    service._members = OwnerIsMember()  # noqa: SLF001
    service._changes = FakeRecorder()  # noqa: SLF001
    service._files = FakeFileRepository([file_row])  # noqa: SLF001

    service.ignore_item(
        project_id=project_id,
        source_id=source.id,
        item_id=folder.id,
        actor=Actor.web(user_id),
    )

    assert folder.sync_status == "ignored"
    assert child.sync_status == "ignored"
    assert folder.ignored_by_user_id == user_id
    assert child.ignored_by_user_id == user_id
    assert folder.ignored_at is not None
    assert child.ignored_at is not None
    assert child.last_error is None
    assert file_row.archived_at is not None
    ((actor, change),) = service._changes.recorded  # noqa: SLF001
    assert (actor, change.action) == (Actor.web(user_id), "archived")


def test_sync_source_skips_files_inside_ignored_folder() -> None:
    project_id = uuid4()
    source = _source(project_id=project_id)
    ignored_folder = SimpleNamespace(
        id=uuid4(),
        connected_source_id=source.id,
        project_id=project_id,
        file_id=None,
        item_type="folder",
        external_id="folder-2",
        parent_external_id=source.root_external_id,
        name="Specs",
        display_path="/Drive docs/Specs",
        provider_mime_type="application/vnd.google-apps.folder",
        content_mime_type=None,
        version=None,
        checksum=None,
        external_modified_at=None,
        sync_status="ignored",
        last_error=None,
        trashed=False,
        ignored_at=datetime(2026, 5, 24, tzinfo=timezone.utc),
        ignored_by_user_id=uuid4(),
        provider_metadata={},
        last_seen_at=None,
        last_synced_at=None,
    )
    queue = FakeQueue()
    files = FakeFileRepository()
    store_files = FakeStoreFileRepository()
    items = FakeConnectedSourceItemRepository([ignored_folder])
    service = ConnectedSourceService(
        FakeSession(),
        providers={"google_drive": FakeProvider()},
    )
    service._sources = FakeConnectedSourceRepository(source)  # noqa: SLF001
    service._items = items  # noqa: SLF001
    service._members = OwnerIsMember()  # noqa: SLF001
    service._changes = FakeRecorder()  # noqa: SLF001
    service._files = files  # noqa: SLF001
    service._stores = FakeStoreRepository()  # noqa: SLF001
    service._store_files = store_files  # noqa: SLF001
    service._file_access = FakeFileAccess()  # noqa: SLF001
    service._storage = FakeStorage()  # noqa: SLF001
    service._queue = queue  # noqa: SLF001

    service.sync_source(source.id)

    assert files.added == []
    assert store_files.added == []
    assert queue.enqueued == []
    ignored_file = items.by_external_id["doc-1"]
    assert ignored_file.sync_status == "ignored"
    assert ignored_file.ignored_at is not None


def test_sync_source_aborts_if_source_is_deleted_after_provider_listing() -> None:
    project_id = uuid4()
    source = _source(project_id=project_id)
    session = FakeSession()
    queue = FakeQueue()
    files = FakeFileRepository()
    store_files = FakeStoreFileRepository()
    items = FakeConnectedSourceItemRepository()
    service = ConnectedSourceService(
        session,
        providers={"google_drive": FakeProvider()},
    )
    service._sources = FakeConnectedSourceRepository(source, exists_values=[False])  # noqa: SLF001
    service._items = items  # noqa: SLF001
    service._members = OwnerIsMember()  # noqa: SLF001
    service._changes = FakeRecorder()  # noqa: SLF001
    service._files = files  # noqa: SLF001
    service._stores = FakeStoreRepository()  # noqa: SLF001
    service._store_files = store_files  # noqa: SLF001
    service._file_access = FakeFileAccess()  # noqa: SLF001
    service._storage = FakeStorage()  # noqa: SLF001
    service._queue = queue  # noqa: SLF001

    with pytest.raises(ConnectedSourceNotFoundError):
        service.sync_source(source.id)

    assert items.added == []
    assert files.added == []
    assert store_files.added == []
    assert queue.enqueued == []
    assert session.rollback_count == 1


class FakeProvider:
    provider = "google_drive"
    scopes = ("https://www.googleapis.com/auth/drive.readonly",)

    def authorization_url(self, *, state: str) -> str:
        return f"https://accounts.example.test/oauth?state={state}"

    def exchange_code(self, code: str) -> dict:
        return {"access_token": code}

    def list_items(self, *, credentials: dict, root_external_id: str):
        return (
            {"access_token": "fresh"},
            [
                ConnectorFolder(
                    external_id="folder-2",
                    parent_external_id=root_external_id,
                    name="Specs",
                    display_path="/Drive docs/Specs",
                    provider_mime_type="application/vnd.google-apps.folder",
                    trashed=False,
                    provider_metadata={"webViewLink": "https://drive.example.test/folder-2"},
                )
            ],
            [
                ConnectorFile(
                    external_id="doc-1",
                    parent_external_id="folder-2",
                    name="Plan.md",
                    display_path="/Drive docs/Specs",
                    provider_mime_type="text/markdown",
                    content_mime_type="text/markdown",
                    version="1",
                    checksum="checksum-1",
                    external_modified_at=datetime(2026, 5, 24, tzinfo=timezone.utc),
                    trashed=False,
                    provider_metadata={"webViewLink": "https://drive.example.test/doc-1"},
                )
            ],
        )

    def download(self, *, credentials: dict, file: ConnectorFile):
        return credentials, DownloadedConnectorFile(
            content=b"# Plan\n",
            mime_type=file.content_mime_type,
        )


class FakeFileAccess:
    def replace(self, file_id, entries) -> None:
        pass


class FakeRecorder:
    def __init__(self) -> None:
        self.recorded: list = []

    def record(self, project_id, actor, *changes) -> None:
        self.recorded.extend((actor, change) for change in changes)


class FakeSession:
    def __init__(self) -> None:
        self.info: dict = {}
        self.commit_count = 0
        self.rollback_count = 0
        self.flush_count = 0

    def commit(self) -> None:
        self.commit_count += 1

    def rollback(self) -> None:
        self.rollback_count += 1

    def flush(self) -> None:
        self.flush_count += 1


class FakeConnectedSourceRepository:
    def __init__(self, source, *, exists_values: list[bool] | None = None) -> None:
        self.source = source
        self.exists_values = exists_values or []

    def get_by_id(self, source_id: UUID):
        return self.source if source_id == self.source.id else None

    def get(self, project_id: UUID, source_id: UUID):
        if self.source.project_id == project_id and self.source.id == source_id:
            return self.source
        return None

    def exists(self, source_id: UUID) -> bool:
        if source_id != self.source.id:
            return False
        if self.exists_values:
            return self.exists_values.pop(0)
        return True


class FakeConnectedSourceItemRepository:
    def __init__(self, rows: list | None = None) -> None:
        self.added = []
        self.rows = rows or []
        self.by_id = {row.id: row for row in self.rows}
        self.by_external_id = {row.external_id: row for row in self.rows}

    def get_by_external_id(self, connected_source_id: UUID, external_id: str):
        return self.by_external_id.get(external_id)

    def get(self, project_id: UUID, connected_source_id: UUID, item_id: UUID):
        row = self.by_id.get(item_id)
        if row is None:
            return None
        if row.project_id == project_id and row.connected_source_id == connected_source_id:
            return row
        return None

    def add(self, item) -> None:
        self.added.append(item)
        self.rows.append(item)
        if item.id is not None:
            self.by_id[item.id] = item
        self.by_external_id[item.external_id] = item

    def list_by_source(self, connected_source_id: UUID):
        return [item for item in self.rows if item.connected_source_id == connected_source_id]


class FakeFileRepository:
    def __init__(self, rows: list | None = None) -> None:
        self.added = []
        self.rows = rows or []
        self.by_id = {row.id: row for row in self.rows}

    def get_by_id(self, file_id: UUID):
        return self.by_id.get(file_id)

    def add(self, file) -> None:
        self.added.append(file)
        self.rows.append(file)
        self.by_id[file.id] = file


class FakeStoreRepository:
    def get_default_for_project(self, project_id: UUID):
        return SimpleNamespace(id=uuid4())


class FakeStoreFileRepository:
    def __init__(self, *statuses: str) -> None:
        self.added = []
        self.statuses = statuses

    def add(self, store_file) -> None:
        if store_file.id is None:
            store_file.id = uuid4()
        self.added.append(store_file)

    def delete_all_for_file(self, project_id: UUID, file_id: UUID) -> None:
        pass

    def list_by_file(self, project_id: UUID, file_id: UUID):
        return [SimpleNamespace(status=status) for status in self.statuses]


class FakeStorage:
    def __init__(self, saved: bytes | None = None) -> None:
        self.saved = saved
        self.puts = 0

    def get(self, key: str) -> bytes:
        if self.saved is None:
            raise FileNotFoundError(key)
        return self.saved

    def put(self, key: str, data: bytes, mime_type: str) -> None:
        self.puts += 1


class FakeQueue:
    def __init__(self) -> None:
        self.enqueued = []

    def enqueue(self, name: str, payload: dict) -> None:
        self.enqueued.append((name, payload))

    def enqueue_with(self, session, name: str, payload: dict) -> None:
        self.enqueue(name, payload)


class OwnerIsMember:
    """The source owner is still a project member, so syncing is allowed."""

    def find(self, project_id, user_id):
        return object()


class FakeNotes:
    def __init__(self, *titles: str) -> None:
        self.rows = [SimpleNamespace(title=title) for title in titles]

    def list_by_files(self, project_id, file_ids):
        return list(self.rows)

    def delete(self, note) -> None:
        self.rows.remove(note)


@pytest.mark.parametrize(
    ("edited", "actions", "left"),
    [
        (True, ["synced", "note_removed", "note_removed"], 0),
        # Only shared with someone: a new export can differ although the text did not change.
        (False, ["synced"], 2),
    ],
)
def test_an_edit_in_drive_removes_the_notes_of_the_file(edited, actions, left) -> None:
    source = _source(uuid4())
    provider = FakeProvider()
    [listed] = provider.list_items(credentials={}, root_external_id="folder-1")[2]
    file = SimpleNamespace(
        id=uuid4(),
        project_id=source.project_id,
        filename=listed.name,
        folder_path=listed.display_path,
        sha256="a" * 64,
        storage_key="key",
        archived_at=None,
    )
    item = SimpleNamespace(
        id=uuid4(),
        connected_source_id=source.id,
        project_id=source.project_id,
        file_id=file.id,
        item_type="file",
        external_id=listed.external_id,
        parent_external_id=listed.parent_external_id,
        version="0",
        checksum="old",
        external_modified_at=None if edited else listed.external_modified_at,
        sync_status="synced",
        trashed=False,
        ignored_at=None,
    )
    assert listed.external_modified_at is not None
    service = ConnectedSourceService(FakeSession(), providers={"google_drive": provider})
    service._sources = FakeConnectedSourceRepository(source)  # noqa: SLF001
    service._items = FakeConnectedSourceItemRepository([item])  # noqa: SLF001
    service._members = OwnerIsMember()  # noqa: SLF001
    service._changes = FakeRecorder()  # noqa: SLF001
    service._notes = FakeNotes("New price", "Contact")  # noqa: SLF001
    service._files = FakeFileRepository([file])  # noqa: SLF001
    service._stores = FakeStoreRepository()  # noqa: SLF001
    service._store_files = FakeStoreFileRepository()  # noqa: SLF001
    service._file_access = FakeFileAccess()  # noqa: SLF001
    service._storage = FakeStorage()  # noqa: SLF001
    service._queue = FakeQueue()  # noqa: SLF001

    service.sync_source(source.id)

    recorded = [change for _, change in service._changes.recorded]  # noqa: SLF001
    assert [change.action for change in recorded] == actions
    assert len(service._notes.rows) == left  # noqa: SLF001


def test_resync_records_what_changed_under_the_sync() -> None:
    project_id = uuid4()
    source = _source(project_id)

    def _item(external_id: str, file_id: UUID, **values) -> SimpleNamespace:
        return SimpleNamespace(
            id=uuid4(),
            connected_source_id=source.id,
            project_id=project_id,
            file_id=file_id,
            item_type="file",
            external_id=external_id,
            parent_external_id="folder-2",
            version="0",
            checksum="old",
            external_modified_at=None,
            sync_status="synced",
            trashed=False,
            ignored_at=None,
            **values,
        )

    changed = SimpleNamespace(
        id=uuid4(),
        project_id=project_id,
        filename="Old plan.md",
        folder_path="/Drive docs",
        sha256="a" * 64,
        storage_key="key",
        archived_at=None,
    )
    removed = SimpleNamespace(id=uuid4(), filename="Gone.md", archived_at=None)
    service = ConnectedSourceService(FakeSession(), providers={"google_drive": FakeProvider()})
    service._sources = FakeConnectedSourceRepository(source)  # noqa: SLF001
    service._items = FakeConnectedSourceItemRepository(  # noqa: SLF001
        [_item("doc-1", changed.id), _item("doc-2", removed.id)]
    )
    service._members = OwnerIsMember()  # noqa: SLF001
    service._changes = FakeRecorder()  # noqa: SLF001
    service._notes = FakeNotes()  # noqa: SLF001
    service._files = FakeFileRepository([changed, removed])  # noqa: SLF001
    service._stores = FakeStoreRepository()  # noqa: SLF001
    service._store_files = FakeStoreFileRepository()  # noqa: SLF001
    service._file_access = FakeFileAccess()  # noqa: SLF001
    service._storage = FakeStorage()  # noqa: SLF001
    service._queue = FakeQueue()  # noqa: SLF001

    service.sync_source(source.id)

    recorded = service._changes.recorded  # noqa: SLF001
    assert {actor for actor, _ in recorded} == {Actor.sync("google_drive")}
    assert [(c.action, c.filename, c.details) for _, c in recorded] == [
        ("renamed", "Plan.md", {"from": "Old plan.md", "to": "Plan.md"}),
        ("moved", "Plan.md", {"from": "/Drive docs", "to": "/Drive docs/Specs"}),
        ("synced", "Plan.md", {}),
        ("archived", "Gone.md", {}),
    ]
    assert recorded[2][1].before_sha256 == "a" * 64
    assert recorded[2][1].after_sha256 == changed.sha256


def _export(text: str, *, minute: int, comment: str | None = None) -> bytes:
    """As Google exports a document: the same parts, with the time of the export."""
    packed = io.BytesIO()
    parts = {"word/document.xml": text, "word/comments.xml": comment}
    with zipfile.ZipFile(packed, "w") as archive:
        for name, part in parts.items():
            if part is not None:
                archive.writestr(zipfile.ZipInfo(name, (2027, 1, 1, 7, minute, 0)), part)
    return packed.getvalue()


SAVED = _export("The price is 5.", minute=1)


@pytest.mark.parametrize(
    ("saved", "content", "statuses", "read_again"),
    [
        pytest.param(SAVED, _export("The price is 5.", minute=9), ["completed"], False, id="same"),
        pytest.param(SAVED, SAVED, ["completed"], False, id="same bytes"),
        pytest.param(SAVED, SAVED, ["in_progress"], False, id="being read"),
        pytest.param(SAVED, _export("The price is 6.", minute=9), ["completed"], True, id="edit"),
        pytest.param(
            SAVED,
            _export("The price is 5.", minute=9, comment="Why?"),
            ["completed"],
            True,
            id="new comment",
        ),
        pytest.param(SAVED, SAVED, ["failed"], True, id="not read before"),
        pytest.param(SAVED, SAVED, [], True, id="never read"),
        pytest.param(None, _export("x", minute=9), ["completed"], True, id="saved copy is gone"),
        pytest.param(b"one", b"two", ["completed"], True, id="not an Office file"),
    ],
)
def test_a_new_version_is_read_again_only_with_new_content(
    saved, content, statuses, read_again
) -> None:
    source = _source(uuid4())
    provider = FakeProvider()
    provider.download = lambda *, credentials, file: (
        credentials,
        DownloadedConnectorFile(content=content, mime_type=file.content_mime_type),
    )
    [listed] = provider.list_items(credentials={}, root_external_id="folder-1")[2]
    file = SimpleNamespace(
        id=uuid4(),
        project_id=source.project_id,
        filename="Old name.md",
        folder_path=listed.display_path,
        sha256=hashlib.sha256(saved or b"").hexdigest(),
        storage_key="key",
        archived_at=None,
    )
    item = SimpleNamespace(
        id=uuid4(),
        connected_source_id=source.id,
        project_id=source.project_id,
        file_id=file.id,
        item_type="file",
        external_id=listed.external_id,
        parent_external_id=listed.parent_external_id,
        version="0",
        checksum=listed.checksum,
        external_modified_at=listed.external_modified_at,
        sync_status="synced",
        trashed=False,
        ignored_at=None,
    )
    service = ConnectedSourceService(FakeSession(), providers={"google_drive": provider})
    service._sources = FakeConnectedSourceRepository(source)  # noqa: SLF001
    service._items = FakeConnectedSourceItemRepository([item])  # noqa: SLF001
    service._members = OwnerIsMember()  # noqa: SLF001
    service._changes = FakeRecorder()  # noqa: SLF001
    service._notes = FakeNotes("New price")  # noqa: SLF001
    service._files = FakeFileRepository([file])  # noqa: SLF001
    service._stores = FakeStoreRepository()  # noqa: SLF001
    service._store_files = FakeStoreFileRepository(*statuses)  # noqa: SLF001
    service._file_access = FakeFileAccess()  # noqa: SLF001
    service._storage = FakeStorage(saved)  # noqa: SLF001
    service._queue = FakeQueue()  # noqa: SLF001

    service.sync_source(source.id)

    assert bool(service._queue.enqueued) == read_again  # noqa: SLF001
    assert bool(service._storage.puts) == read_again  # noqa: SLF001
    # The next sync does not download it again, and a new name still arrives.
    assert (item.version, item.sync_status) == (listed.version, "synced")
    assert file.filename == listed.name
    actions = [change.action for _, change in service._changes.recorded]  # noqa: SLF001
    assert "renamed" in actions
    if not read_again:
        assert actions == ["renamed"]
