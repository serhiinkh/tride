"""Google Drive is asked what changed, and a sync starts when it matters for the folder."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from engine.connectors import (
    AccessEntry,
    ChangePosition,
    ConnectorChange,
    ConnectorFile,
    GoogleDriveAccessEndedError,
    GoogleDriveChangesLostError,
)
from engine.connectors.crypto import encrypt_text
from engine.connectors.google_drive import GoogleDriveAPIError, GoogleDriveProvider
from engine.models import (
    ConnectedSource,
    ConnectedSourceItem,
    File,
    FileAccess,
    FileNote,
    Folder,
    Project,
    ProjectMember,
    User,
)
from engine.repositories import FileAccessRepository
from engine.services import ConnectedSourceService
from engine.services.drive_changes import Reaction, reaction_to

ANN = AccessEntry("user", "ann@example.com")
SAM = AccessEntry("user", "sam@example.com")
WRITTEN = datetime(2026, 12, 1, tzinfo=timezone.utc)
LATER = WRITTEN + timedelta(days=1)
FOLDER = "application/vnd.google-apps.folder"
DOCUMENT = "application/vnd.google-apps.document"


@compiles(JSONB, "sqlite")
def _jsonb_as_json(element, compiler, **kw) -> str:
    return "JSON"


# --- What Google answers ---


def _google(*pages, status: int = 200):
    requests: list[httpx.Request] = []
    answers = list(pages)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if path.endswith("/permissions"):
            entry = {"type": "user", "emailAddress": "ann@example.com"}
            return httpx.Response(200, json={"permissions": [entry]})
        if path.endswith("/changes"):
            return httpx.Response(status, json=answers.pop(0) if answers else {})
        if path.endswith("/startPageToken"):
            return httpx.Response(200, json={"startPageToken": "7"})
        return httpx.Response(200, json={"id": "root", "name": "Root", "driveId": "drive"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GoogleDriveProvider(client=client), requests


def _read(provider, position=ChangePosition("1"), known=frozenset()):
    _, changes, end = provider.list_changes(
        credentials={"access_token": "t"}, position=position, known_ids=set(known)
    )
    return changes, end


def _entry(file_id: str, **file) -> dict:
    return {"changeType": "file", "fileId": file_id, "file": {"id": file_id, **file}}


def test_reads_all_pages_of_the_log() -> None:
    text = _entry("two", name="two", mimeType=DOCUMENT, parents=["inner"], permissions=[])
    folder = _entry("inner", name="inner", mimeType=FOLDER, parents=["root"])
    trashed = _entry("old", name="old", mimeType=DOCUMENT, trashed=True)
    gone = {"changeType": "file", "fileId": "gone", "removed": True}
    form = _entry("form", name="f", mimeType="application/vnd.google-apps.form", parents=["root"])
    provider, requests = _google(
        {"changes": [text, folder, trashed], "nextPageToken": "2"},
        {"changes": [gone, form], "newStartPageToken": "3"},
    )

    changes, end = _read(provider, known={"two"})

    assert end == ChangePosition("3")
    assert [r.url.params["pageToken"] for r in requests] == ["1", "2"]
    assert all("driveId" not in r.url.params for r in requests)
    two, inner, old, lost, skipped = changes
    # The same name as in a full listing, or every look would see a renamed file.
    assert (two.name, two.parent_external_ids, two.file.access) == ("two.docx", ("inner",), ())
    assert (inner.name, inner.is_folder) == ("inner", True)
    assert old.removed and lost.removed
    assert (skipped.file, skipped.is_folder, skipped.removed) == (None, False, False)


def test_a_shared_drive_has_its_own_log() -> None:
    provider, requests = _google(
        {
            "changes": [
                _entry("a", name="a.pdf", mimeType="application/pdf", driveId="drive"),
                _entry("b", name="b.pdf", mimeType="application/pdf", driveId="drive"),
            ],
            "newStartPageToken": "8",
        }
    )
    _, position = provider.change_position(
        credentials={"access_token": "t"}, root_external_id="root"
    )
    assert position == ChangePosition("7", "drive")

    changes, end = _read(provider, position, known={"a"})

    assert end == ChangePosition("8", "drive")
    assert requests[1].url.params["driveId"] == requests[2].url.params["driveId"] == "drive"
    # Only files that Tride has need the extra request.
    assert [r.url.path for r in requests[3:]] == ["/drive/v3/files/a/permissions"]
    assert [change.file.access for change in changes] == [(ANN,), None]


def test_changed_members_of_a_shared_drive_need_a_full_listing() -> None:
    members = {"changes": [{"changeType": "drive", "driveId": "d"}], "newStartPageToken": "2"}

    assert _read(_google(members)[0], ChangePosition("1", "d"))[0] is None
    assert _read(_google(members)[0])[0] == []


def test_a_very_long_log_needs_a_full_listing() -> None:
    pages = [{"changes": [], "nextPageToken": "next"}] * 30
    provider, requests = _google(*pages)

    assert _read(provider)[0] is None
    assert len(requests) == 20


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (400, GoogleDriveChangesLostError),
        (403, GoogleDriveChangesLostError),
        (404, GoogleDriveChangesLostError),
        (500, GoogleDriveAPIError),
    ],
)
def test_a_lost_place_differs_from_a_short_problem(status, error) -> None:
    with pytest.raises(GoogleDriveAPIError) as raised:
        _read(_google({}, status=status)[0])
    assert type(raised.value) is error


def test_too_many_requests_do_not_lose_the_place() -> None:
    provider, _ = _google({"reason": "userRateLimitExceeded"}, status=403)
    with pytest.raises(GoogleDriveAPIError) as raised:
        _read(provider)
    assert not isinstance(raised.value, GoogleDriveChangesLostError)


# --- What a change means. The first cases are what Google reported in a real Drive. ---


def _file(access=(ANN,), modified=WRITTEN, checksum=None) -> ConnectorFile:
    return ConnectorFile(
        external_id="two", parent_external_id="inner", name="two.docx", display_path="",
        provider_mime_type=DOCUMENT, content_mime_type="", version="9", checksum=checksum,
        external_modified_at=modified, trashed=False, provider_metadata={}, access=access,
    )  # fmt: skip


def _two(external_id="two", *, parents=("inner",), name="two.docx", removed=False, **file):
    if removed:
        return ConnectorChange(external_id, removed=True)
    return ConnectorChange(external_id, False, name, parents, file=_file(**file))


def _inner(*, parents=("root",), name="inner", external_id="inner") -> ConnectorChange:
    return ConnectorChange(external_id, False, name, parents, is_folder=True)


def _items(**two) -> dict[str, ConnectedSourceItem]:
    inner = ConnectedSourceItem(
        external_id="inner", item_type="folder", name="inner", parent_external_id="root",
        sync_status="synced",
    )  # fmt: skip
    values = {
        "external_id": "two", "item_type": "file", "name": "two.docx", "file_id": uuid4(),
        "parent_external_id": "inner", "sync_status": "synced", "external_modified_at": WRITTEN,
    }  # fmt: skip
    return {"inner": inner, "two": ConnectedSourceItem(**{**values, **two})}


NOTHING, WHEN_QUIET, NOW = Reaction


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        pytest.param(_two(access=(ANN, SAM)), NOW, id="shared"),
        pytest.param(_two(access=()), NOW, id="share removed"),
        pytest.param(_two(access=None), NOW, id="sharing hidden now"),
        pytest.param(_inner(parents=("elsewhere",)), NOW, id="folder moved out"),
        pytest.param(ConnectorChange("inner", removed=True), NOW, id="folder in the trash"),
        pytest.param(_two(removed=True), NOW, id="file in the trash"),
        pytest.param(_two(), NOTHING, id="only a new version, such as a comment"),
        pytest.param(_inner(), NOTHING, id="folder touched"),
        pytest.param(_two(modified=LATER), WHEN_QUIET, id="edited"),
        pytest.param(_two(modified=LATER, access=()), NOW, id="edited and share removed"),
        pytest.param(_two(checksum="new"), WHEN_QUIET, id="new content"),
        pytest.param(_two(name="three.docx"), NOW, id="renamed"),
        pytest.param(_two(parents=("root",)), NOW, id="moved inside"),
        pytest.param(_two(parents=()), NOW, id="new place not visible"),
        pytest.param(_two("new"), NOW, id="new file"),
        pytest.param(_inner(external_id="new"), NOW, id="new folder"),
        pytest.param(_two("new", parents=("elsewhere",)), NOTHING, id="new file elsewhere"),
        pytest.param(ConnectorChange("other", removed=True), NOTHING, id="deleted elsewhere"),
        pytest.param(ConnectorChange("form", False, "", ("root",)), NOTHING, id="a form"),
        pytest.param(ConnectorChange("root", removed=True), NOW, id="connected folder deleted"),
        pytest.param(_inner(external_id="root", parents=()), NOTHING, id="connected folder"),
    ],
)
def test_what_a_change_needs(change, expected) -> None:
    reaction = reaction_to(
        [change], root_external_id="root", items=_items(), saved_access=lambda _: [ANN]
    )
    assert reaction == expected


def test_files_that_left_the_folder_matter_only_when_they_come_back() -> None:
    def react(change):
        return reaction_to(
            [change],
            root_external_id="root",
            items=_items(sync_status="deleted"),
            saved_access=lambda _: [],
        )

    assert react(_two(parents=("elsewhere",), modified=LATER)) == NOTHING
    assert react(_two(removed=True)) == NOTHING
    assert react(_two()) == NOW


def test_edits_of_excluded_files_are_skipped_but_not_their_sharing() -> None:
    def react(change):
        return reaction_to(
            [change],
            root_external_id="root",
            items=_items(ignored_at=WRITTEN, sync_status="ignored"),
            saved_access=lambda _: [ANN],
        )

    assert react(_two(modified=LATER)) == NOTHING
    assert react(_two(access=())) == NOW


def test_the_strongest_change_decides() -> None:
    changes = [_two(modified=LATER), _two(access=()), _inner()]
    for some, expected in ((changes, NOW), (changes[::2], WHEN_QUIET), ([], NOTHING)):
        reaction = reaction_to(
            some, root_external_id="root", items=_items(), saved_access=lambda _: [ANN]
        )
        assert reaction == expected


# --- What Tride does with it ---


class FakeGoogle:
    def __init__(self) -> None:
        self.changes: list[ConnectorChange] | None = []
        self.files: list[ConnectorFile] = []
        self.error: Exception | None = None
        self.position_error: Exception | None = None
        self.during = lambda: None
        self.asked: list[ChangePosition] = []

    def list_changes(self, *, credentials, position, known_ids):
        self.asked.append(position)
        self.during()
        if self.error:
            raise self.error
        return credentials, self.changes, ChangePosition("2", position.drive_id)

    def change_position(self, *, credentials, root_external_id):
        if self.position_error:
            raise self.position_error
        return credentials, ChangePosition("5", "drive")

    def list_items(self, *, credentials, root_external_id):
        return credentials, [], self.files

    def account_id(self, credentials):
        return "account"


@pytest.fixture
def env(google_drive_on):
    engine = create_engine("sqlite://")
    for model in (
        User, Project, ProjectMember, Folder, File, FileAccess, FileNote,
        ConnectedSource, ConnectedSourceItem,
    ):  # fmt: skip
        model.__table__.create(engine)
    google = FakeGoogle()
    with Session(engine) as session:
        user = User(id=uuid4(), email="owner@example.com")
        project = Project(id=uuid4(), name="P", slug="p", created_by_user_id=user.id)
        source = ConnectedSource(
            id=uuid4(), project_id=project.id, owner_user_id=user.id, provider="google_drive",
            display_name="Plans", status="active", root_external_id="root",
            encrypted_credentials=encrypt_text(json.dumps({"refresh_token": "r"})),
            provider_metadata={"account_id": "account", "changes": {"token": "1"}},
            next_sync_at=datetime.now(timezone.utc) + timedelta(hours=1),
            access_checked_at=datetime.now(timezone.utc),
        )  # fmt: skip
        file = File(
            id=uuid4(), project_id=project.id, filename="a.md", mime_type="text/markdown",
            byte_size=1, sha256="a", storage_key="a", source_type="connector",
        )  # fmt: skip
        item = ConnectedSourceItem(
            connected_source_id=source.id, project_id=project.id, file_id=file.id,
            external_id="a", parent_external_id="root", name="a.md", sync_status="synced",
            version="1",
        )  # fmt: skip
        member = ProjectMember(project_id=project.id, user_id=user.id, role="owner")
        session.add_all([user, project, source, member, file, item])
        session.flush()
        FileAccessRepository(session).replace(file.id, [ANN])
        session.commit()
        service = ConnectedSourceService(session, providers={"google_drive": google})
        queued: list[str] = []
        service._queue = SimpleNamespace(enqueue=lambda task, payload: queued.append(task))
        service._changes = SimpleNamespace(record=lambda *a: None)
        yield SimpleNamespace(
            session=session, google=google, service=service, source=source, queued=queued
        )
    engine.dispose()


def _saved(env) -> dict:
    return env.source.provider_metadata["changes"]


GONE = ConnectorChange("a", removed=True)
SYNC = ["connected_source_sync_job"]


def _edit() -> ConnectorChange:
    file = ConnectorFile(
        external_id="a", parent_external_id="root", name="a.md", display_path="",
        provider_mime_type="", content_mime_type="", version="2", checksum="new",
        external_modified_at=None, trashed=False, provider_metadata={}, access=(ANN,),
    )  # fmt: skip
    return ConnectorChange("a", False, "a.md", ("root",), file=file)


def test_an_unchanged_folder_costs_one_question(env) -> None:
    env.service.check_changes(env.source.id)

    assert (env.queued, env.source.status) == ([], "active")
    assert env.google.asked == [ChangePosition("1")]
    assert _saved(env) == {"token": "2"}
    assert env.source.provider_metadata["account_id"] == "account"


@pytest.mark.parametrize("changes", [[GONE], None])
def test_a_change_starts_one_sync(env, changes) -> None:
    env.google.changes = changes

    for _ in range(2):
        env.service.check_changes(env.source.id)

    assert (env.queued, env.source.status) == (SYNC, "syncing")
    # A failed sync would otherwise lose the change.
    assert _saved(env) == {"token": "1"}


def test_an_edit_waits_until_nobody_writes(env) -> None:
    env.google.changes = [_edit()]
    env.service.check_changes(env.source.id)
    first = _saved(env)["edited_at"]
    env.service.check_changes(env.source.id)
    assert (env.queued, _saved(env)["token"]) == ([], "2")
    assert _saved(env)["edited_at"] > first

    env.google.changes = []
    env.service.check_changes(env.source.id)
    assert env.queued == []

    quiet = datetime.now(timezone.utc) - timedelta(minutes=11)
    env.source.provider_metadata = {"changes": {"token": "2", "edited_at": quiet.isoformat()}}
    env.session.commit()
    env.service.check_changes(env.source.id)
    assert env.queued == SYNC


def test_a_sync_saves_where_the_log_ended_before_it(env) -> None:
    env.source.provider_metadata = {"changes": {"token": "1", "edited_at": "2027-01-01"}}
    env.session.commit()

    env.service.sync_source(env.source.id)

    assert env.source.status == "active"
    assert _saved(env) == {"token": "5", "drive_id": "drive"}


def test_a_folder_syncs_without_a_change_log(env) -> None:
    env.google.position_error = GoogleDriveAPIError("403")

    env.service.sync_source(env.source.id)

    assert (env.source.status, _saved(env)) == ("active", {"token": "1"})


def test_a_lost_place_waits_for_the_regular_sync(env) -> None:
    env.google.error = GoogleDriveChangesLostError("410")

    env.service.check_changes(env.source.id)

    assert (env.queued, env.source.status) == ([], "active")
    assert env.source.provider_metadata == {"account_id": "account"}


def test_a_short_problem_changes_nothing(env) -> None:
    env.google.error = GoogleDriveAPIError("500")

    env.service.check_changes(env.source.id)

    assert (env.queued, env.source.status, _saved(env)) == ([], "active", {"token": "1"})


def test_ended_access_asks_to_reconnect(env) -> None:
    env.google.error = GoogleDriveAccessEndedError()

    env.service.check_changes(env.source.id)

    assert env.source.status == "error"
    assert "Reconnect the folder" in env.source.last_error


@pytest.mark.parametrize("change", ["sync", "finished sync", "reconnect", "disconnect"])
def test_what_happens_during_the_look_wins(env, change) -> None:
    env.google.changes = [GONE]

    def interfere() -> None:
        if change == "sync":
            env.source.status = "syncing"
        elif change == "finished sync":
            env.source.provider_metadata = {"changes": {"token": "9"}}
        elif change == "reconnect":
            env.source.encrypted_credentials = encrypt_text("{}")
        else:
            env.session.delete(env.source)
        env.session.commit()

    env.google.during = interfere
    env.service.check_changes(env.source.id)
    assert env.queued == []


@pytest.mark.parametrize("status", ["error", "paused", "syncing"])
def test_only_active_folders_are_looked_at(env, status) -> None:
    env.source.status = status
    env.session.commit()

    env.service.check_changes(env.source.id)
    env.service.enqueue_due_sources()

    assert env.google.asked == []
    assert "connected_source_changes_job" not in env.queued


def test_folders_are_looked_at_in_every_round_unless_they_sync_anyway(env) -> None:
    env.service.enqueue_due_sources()
    assert env.queued == ["connected_source_changes_job"]

    env.queued.clear()
    env.source.next_sync_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    env.session.commit()
    env.service.enqueue_due_sources()
    assert env.queued == SYNC

    # Folders from before this version get their place with the next sync.
    env.queued.clear()
    env.source.provider_metadata = {}
    env.session.commit()
    env.service.enqueue_due_sources()
    assert env.queued == []
