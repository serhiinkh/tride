"""Who can open a connected file: read from Google Drive during a sync and every hour."""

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

from engine.connectors import AccessEntry, ConnectorFile, GoogleDriveAccessEndedError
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
from engine.repositories import ConnectedSourceRepository, FileAccessRepository
from engine.services import ConnectedSourceService

ANN = AccessEntry("user", "ann@example.com")
TEAM = AccessEntry("group", "team@example.com")
OLD = datetime(2026, 12, 1, tzinfo=timezone.utc)


@compiles(JSONB, "sqlite")
def _jsonb_as_json(element, compiler, **kw) -> str:
    return "JSON"


# --- What Google answers ---


def _drive(item: dict, permissions=None) -> tuple[GoogleDriveProvider, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/permissions"):
            requests.append(request)
            return permissions(request)
        if path.endswith("/files/root"):
            return httpx.Response(200, json={"id": "root", "name": "Root"})
        file = {"id": "f", "name": "plan.pdf", "mimeType": "application/pdf", **item}
        return httpx.Response(200, json={"files": [file]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GoogleDriveProvider(client=client), requests


def _access(provider: GoogleDriveProvider):
    _, _, [file] = provider.list_items(credentials={"access_token": "t"}, root_external_id="root")
    return file.access


def test_reads_every_kind_of_sharing() -> None:
    provider, requests = _drive(
        {
            "permissions": [
                {"type": "user", "emailAddress": "Ann@Example.com"},
                {"type": "group", "emailAddress": "team@example.com"},
                {"type": "domain", "domain": "Example.com"},
                {"type": "anyone"},
                {
                    "type": "user",
                    "emailAddress": "sam@example.com",
                    "expirationTime": "2027-01-01T00:00:00Z",
                },
            ]
        }
    )

    assert _access(provider) == (
        ANN,
        TEAM,
        AccessEntry("domain", "example.com"),
        AccessEntry("anyone"),
        AccessEntry("user", "sam@example.com", datetime(2027, 1, 1, tzinfo=timezone.utc)),
    )
    assert requests == []


@pytest.mark.parametrize(
    "permission",
    [
        {"type": "user", "emailAddress": "gone@example.com", "deleted": True},
        {"type": "anyone", "view": "published"},
        {"type": "user", "emailAddress": "sam@example.com", "view": "metadata"},
        {"type": "user"},
        {"type": "domain"},
        {"type": "something-new", "emailAddress": "sam@example.com"},
    ],
)
def test_entries_that_do_not_open_the_file_are_left_out(permission) -> None:
    assert _access(_drive({"permissions": [permission]})[0]) == ()


@pytest.mark.parametrize("ending_first", [True, False])
def test_the_longer_access_of_one_person_counts(ending_first) -> None:
    ending = {
        "type": "user",
        "emailAddress": "ann@example.com",
        "expirationTime": "2027-01-01T00:00:00Z",
    }
    lasting = {"type": "user", "emailAddress": "ann@example.com"}
    permissions = [ending, lasting] if ending_first else [lasting, ending]

    assert _access(_drive({"permissions": permissions})[0]) == (ANN,)


def test_a_hidden_list_is_not_an_empty_list() -> None:
    assert _access(_drive({})[0]) is None


def test_shared_drive_files_need_their_own_request_with_all_pages() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if "pageToken" not in request.url.params:
            first = {"type": "user", "emailAddress": "ann@example.com"}
            return httpx.Response(200, json={"permissions": [first], "nextPageToken": "2"})
        second = {"type": "group", "emailAddress": "team@example.com"}
        return httpx.Response(200, json={"permissions": [second]})

    provider, requests = _drive({"driveId": "d"}, answer)

    assert _access(provider) == (ANN, TEAM)
    assert [r.url.params["supportsAllDrives"] for r in requests] == ["true", "true"]


def test_a_refused_list_differs_from_too_many_requests() -> None:
    refused = httpx.Response(403, json={"reason": "insufficientFilePermissions"})
    assert _access(_drive({"driveId": "d"}, lambda _: refused)[0]) is None

    for busy in (
        httpx.Response(403, json={"reason": "userRateLimitExceeded"}),
        httpx.Response(429, json={}),
        httpx.Response(500, json={}),
    ):
        with pytest.raises(GoogleDriveAPIError):
            _access(_drive({"driveId": "d"}, lambda _, busy=busy: busy)[0])


# --- What Tride saves ---


class FakeGoogle:
    def __init__(self) -> None:
        self.files: list[ConnectorFile] = []
        self.error: Exception | None = None
        self.during_listing = lambda: None

    def list_items(self, *, credentials: dict, root_external_id: str):
        self.during_listing()
        if self.error:
            raise self.error
        return credentials, [], self.files

    def account_id(self, credentials: dict) -> str:
        return "account"


def _connector_file(external_id: str, access) -> ConnectorFile:
    return ConnectorFile(
        external_id=external_id,
        parent_external_id="root",
        name=f"{external_id}.md",
        display_path="/Root",
        provider_mime_type="text/markdown",
        content_mime_type="text/markdown",
        version="1",
        checksum=None,
        external_modified_at=None,
        trashed=False,
        provider_metadata={},
        access=access,
    )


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
            id=uuid4(),
            project_id=project.id,
            owner_user_id=user.id,
            provider="google_drive",
            display_name="Plans",
            status="active",
            root_external_id="root",
            encrypted_credentials=encrypt_text(json.dumps({"refresh_token": "r"})),
        )
        session.add_all([user, project, source])
        session.add(ProjectMember(project_id=project.id, user_id=user.id, role="owner"))
        files = {}
        for name in ("a", "b"):
            files[name] = File(
                id=uuid4(),
                project_id=project.id,
                filename=f"{name}.md",
                mime_type="text/markdown",
                byte_size=1,
                sha256=name,
                storage_key=name,
                source_type="connector",
            )
            session.add(files[name])
            session.add(
                ConnectedSourceItem(
                    connected_source_id=source.id,
                    project_id=project.id,
                    file_id=files[name].id,
                    external_id=name,
                    name=f"{name}.md",
                    sync_status="synced",
                    version="1",
                )
            )
        session.commit()
        service = ConnectedSourceService(session, providers={"google_drive": google})
        queued: list[tuple] = []
        service._queue = SimpleNamespace(enqueue=lambda *job: queued.append(job))
        service._changes = SimpleNamespace(record=lambda *a: None)
        yield SimpleNamespace(
            session=session,
            google=google,
            service=service,
            source=source,
            files=files,
            queued=queued,
            lists=lambda: {
                name: FileAccessRepository(session).list_by_file(file.id)
                for name, file in files.items()
            },
        )
    engine.dispose()


@pytest.mark.parametrize("how", ["check_access", "sync_source"])
def test_lists_are_replaced(env, how) -> None:
    FileAccessRepository(env.session).replace(env.files["a"].id, [TEAM])
    env.session.commit()
    env.google.files = [_connector_file("a", (ANN,)), _connector_file("b", None)]

    getattr(env.service, how)(env.source.id)

    assert env.lists() == {"a": [ANN], "b": []}
    assert env.source.access_checked_at is not None
    assert all(file.access_checked_at is not None for file in env.files.values())


def test_a_file_that_is_no_longer_listed_loses_its_list(env) -> None:
    FileAccessRepository(env.session).replace(env.files["b"].id, [ANN])
    env.session.commit()
    env.google.files = [_connector_file("a", (ANN,))]

    env.service.check_access(env.source.id)

    assert env.lists() == {"a": [ANN], "b": []}
    assert env.files["b"].archived_at is None


def test_nothing_changes_when_google_does_not_answer(env) -> None:
    FileAccessRepository(env.session).replace(env.files["a"].id, [ANN])
    env.files["a"].access_checked_at = OLD
    env.session.commit()
    env.google.error = GoogleDriveAPIError("500")

    env.service.check_access(env.source.id)

    assert env.lists()["a"] == [ANN]
    assert env.files["a"].access_checked_at.replace(tzinfo=timezone.utc) == OLD
    assert (env.source.status, env.source.access_checked_at) == ("active", None)


def test_ended_access_asks_to_reconnect(env) -> None:
    env.google.error = GoogleDriveAccessEndedError()

    env.service.check_access(env.source.id)

    assert env.source.status == "error"
    assert "Reconnect the folder" in env.source.last_error


@pytest.mark.parametrize("change", ["sync", "reconnect", "disconnect"])
def test_a_change_during_the_check_wins(env, change) -> None:
    env.google.files = [_connector_file("a", (ANN,))]

    def interfere() -> None:
        if change == "sync":
            env.source.status = "syncing"
        elif change == "reconnect":
            env.source.encrypted_credentials = encrypt_text("{}")
        else:
            env.session.delete(env.source)
        env.session.commit()

    env.google.during_listing = interfere

    env.service.check_access(env.source.id)

    assert env.lists() == {"a": [], "b": []}


@pytest.mark.parametrize("status", ["error", "paused", "syncing"])
def test_only_active_folders_are_checked(env, status) -> None:
    env.source.status = status
    env.session.commit()
    env.google.during_listing = lambda: pytest.fail("asked Google")

    env.service.check_access(env.source.id)


def test_lists_are_read_every_hour(env) -> None:
    now = datetime.now(timezone.utc)
    due = ConnectedSourceRepository(env.session).list_access_due
    env.source.next_sync_at = now + timedelta(hours=5)

    for minutes, expected in ((None, 1), (30, 0), (59, 1)):
        env.source.access_checked_at = minutes and now - timedelta(minutes=minutes)
        env.session.commit()
        assert len(due(now)) == expected

    env.service.enqueue_due_sources()
    assert [name for name, _ in env.queued] == ["connected_source_access_job"]


def test_a_folder_that_syncs_now_is_not_checked_twice(env) -> None:
    env.source.next_sync_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    env.session.commit()

    env.service.enqueue_due_sources()

    assert [name for name, _ in env.queued] == ["connected_source_sync_job"]
