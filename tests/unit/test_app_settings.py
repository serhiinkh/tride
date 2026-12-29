"""Admins set up Google Drive in Tride (D-097)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from api.auth.cookie import current_user
from api.dependencies import get_app_settings_service, get_google_drive_provider
from api.routers.admin import router
from engine.config import get_settings
from engine.connectors import GoogleDriveProvider
from engine.connectors.crypto import encrypt_text
from engine.dto import UserDTO
from engine.models import AppSetting, ConnectedSource, Project, ProjectMember, User
from engine.services import (
    AppSettingsService,
    ConnectedSourceAppOffError,
    ConnectedSourceService,
)

CLIENT_ID = "123-abc.apps.googleusercontent.com"
OTHER_CLIENT_ID = "456-def.apps.googleusercontent.com"
SECRET = "top-secret-value"
URL = "/v1/admin/apps/google-drive"


@compiles(JSONB, "sqlite")
def _jsonb_as_json(element, compiler, **kw) -> str:
    return "JSON"


@pytest.fixture(autouse=True)
def server_configuration(monkeypatch):
    """Starts without Drive. A test sets it with the returned function."""

    def configure(client_id: str = "", client_secret: str = "") -> None:
        monkeypatch.setenv("GOOGLE_DRIVE_CLIENT_ID", client_id)
        monkeypatch.setenv("GOOGLE_DRIVE_CLIENT_SECRET", client_secret)
        monkeypatch.setenv("GOOGLE_DRIVE_REDIRECT_URI", "")
        monkeypatch.setenv("CONNECTOR_TOKEN_SECRET", "test-key")
        get_settings.cache_clear()

    configure()
    return configure


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    for model in (User, Project, ProjectMember, ConnectedSource, AppSetting):
        model.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _client(session, *, is_admin: bool = True) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_app_settings_service] = lambda: AppSettingsService(session)
    app.dependency_overrides[current_user] = lambda: UserDTO.model_construct(
        id=uuid4(), is_admin=is_admin
    )
    return TestClient(app)


def _save(client, **changes):
    body = {"enabled": True, "client_id": CLIENT_ID, "client_secret": SECRET, **changes}
    return client.put(URL, json=body)


def test_admin_sets_up_drive_and_never_sees_the_secret_again(session) -> None:
    client = _client(session)
    before = client.get(URL).json()
    assert before["status"] == "not_set_up"
    assert before["redirect_uri"].endswith("/v1/connectors/google-drive/callback")

    saved = _save(client)

    assert saved.status_code == 200
    assert saved.json()["status"] == "on"
    assert saved.json()["client_id"] == CLIENT_ID
    assert SECRET not in saved.text + client.get(URL).text
    assert SECRET not in session.get(AppSetting, "google_drive").encrypted_client_secret
    assert AppSettingsService(session).google_drive_client().client_secret == SECRET


def test_turning_off_keeps_the_client(session) -> None:
    client = _client(session)
    _save(client)

    assert _save(client, enabled=False, client_secret=None).json()["status"] == "off"
    apps = AppSettingsService(session)
    assert not apps.google_drive_is_on()
    assert apps.google_drive_client().client_secret == SECRET
    assert _save(client, client_secret="").json()["status"] == "on"


def test_another_client_needs_its_own_secret(session) -> None:
    client = _client(session)
    assert _save(client, client_secret=None).status_code == 422
    _save(client)

    assert _save(client, client_id=OTHER_CLIENT_ID, client_secret=None).status_code == 422
    assert client.get(URL).json()["client_id"] == CLIENT_ID
    assert _save(client, client_id="something else").status_code == 422


def test_server_configuration_wins_and_cannot_be_changed(session, server_configuration) -> None:
    client = _client(session)
    _save(client, enabled=False)
    server_configuration(OTHER_CLIENT_ID, "server-secret")

    shown = client.get(URL).json()

    assert (shown["status"], shown["managed_by_server"]) == ("on", True)
    assert shown["client_id"] == OTHER_CLIENT_ID
    assert _save(client).status_code == 409
    assert AppSettingsService(session).google_drive_client().client_secret == "server-secret"


def test_only_admins_reach_the_settings(session) -> None:
    client = _client(session, is_admin=False)

    assert client.get(URL).status_code == 403
    assert _save(client).status_code == 403
    assert session.get(AppSetting, "google_drive") is None


def test_a_change_applies_to_the_next_google_request(session) -> None:
    client = _client(session)
    apps = AppSettingsService(session)
    requests = []

    def google(request: httpx.Request) -> httpx.Response:
        requests.append(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"access_token": "a", "expires_in": 3600})

    drive = GoogleDriveProvider(
        httpx.Client(transport=httpx.MockTransport(google)), oauth_client=apps.google_drive_client
    )
    _save(client)
    url = urlparse(drive.authorization_url(state="s"))
    assert parse_qs(url.query)["client_id"] == [CLIENT_ID]

    _save(client, client_id=OTHER_CLIENT_ID, client_secret="second")
    drive.exchange_code("code")

    assert requests[0]["client_id"] == [OTHER_CLIENT_ID]
    assert requests[0]["client_secret"] == ["second"]


def _source_service(session, monkeypatch) -> tuple[ConnectedSourceService, list, ConnectedSource]:
    jobs = []
    monkeypatch.setattr(
        "engine.services.connected_source_service.get_queue",
        lambda: SimpleNamespace(enqueue=lambda *job: jobs.append(job)),
    )
    source = ConnectedSource(
        id=uuid4(),
        project_id=uuid4(),
        owner_user_id=uuid4(),
        provider="google_drive",
        display_name="Plans",
        status="active",
        root_external_id="f1",
        scopes=[],
        encrypted_credentials=encrypt_text("{}"),
        credential_metadata={},
        provider_metadata={},
        next_sync_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    session.add(source)
    session.add(
        ProjectMember(project_id=source.project_id, user_id=source.owner_user_id, role="member")
    )
    session.commit()
    google = SimpleNamespace(list_items=lambda **_: pytest.fail("synced while Drive is off"))
    return ConnectedSourceService(session, providers={"google_drive": google}), jobs, source


def test_nothing_syncs_while_drive_is_off_and_it_continues_after(session, monkeypatch) -> None:
    client = _client(session)
    _save(client, enabled=False)
    service, jobs, source = _source_service(session, monkeypatch)

    assert service.enqueue_due_sources() == 0
    with pytest.raises(ConnectedSourceAppOffError):
        service.enqueue_sync(source.project_id, source.id)
    assert jobs == []
    assert client.get(URL).json()["connected_folders"] == 1

    _save(client, client_secret=None)
    assert service.enqueue_due_sources() == 1
    assert [job[0] for job in jobs] == ["connected_source_sync_job"]


def test_a_sync_queued_before_turning_off_waits(session, monkeypatch) -> None:
    client = _client(session)
    _save(client, enabled=False)
    service, _, source = _source_service(session, monkeypatch)
    source.status = "syncing"
    session.commit()

    assert service.sync_source(source.id).status == "active"
    assert source.encrypted_credentials

    _save(client, client_secret=None)
    assert service.enqueue_due_sources() == 1


@pytest.mark.parametrize(
    ("status", "error", "problem"),
    [
        (401, "invalid_client", "refused"),
        (401, "deleted_client", "refused"),
        (400, "invalid_grant", None),
        (503, "backend_error", None),
        (None, None, None),
    ],
)
def test_the_apps_page_learns_whether_google_accepts_the_client(
    session, status, error, problem
) -> None:
    sent = []

    def answer(request):
        sent.append(parse_qs(request.content.decode()))
        if status is None:
            raise httpx.ConnectError("offline")
        return httpx.Response(status, json={"error": error})

    apps = AppSettingsService(session)
    google = GoogleDriveProvider(
        httpx.Client(transport=httpx.MockTransport(answer)), oauth_client=apps.google_drive_client
    )
    client = _client(session)
    client.app.dependency_overrides[get_google_drive_provider] = lambda: google

    assert client.get(f"{URL}/check").json() == {"problem": None}
    assert sent == []  # Not set up, so there is nothing to ask.

    _save(client)
    checked = client.get(f"{URL}/check")

    assert checked.json() == {"problem": problem}
    assert SECRET not in checked.text
    assert sent[0]["client_id"] == [CLIENT_ID]

    session.query(AppSetting).one().encrypted_client_secret = "not encrypted"
    assert client.get(f"{URL}/check").json() == {"problem": "unreadable"}
