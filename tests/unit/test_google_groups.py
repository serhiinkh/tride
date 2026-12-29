"""A Google Workspace administrator lets Tride read who is in a group. Google is simulated."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from api.auth.cookie import current_user
from api.dependencies import get_google_groups_provider
from api.routers.admin import router
from api.routers.projects import connected_sources_callback_router
from engine.config import get_settings
from engine.connectors import GOOGLE_GROUPS_SCOPE, GoogleGroupsProvider
from engine.connectors.crypto import decrypt_text, encrypt_text
from engine.connectors.google_drive import GoogleDriveAPIError
from engine.db import get_session
from engine.dto import UserDTO
from engine.models import (
    AccessGroup,
    AccessGroupMember,
    AppSetting,
    ConnectedSource,
    File,
    FileAccess,
    Folder,
    GroupConnection,
    Project,
    ProjectMember,
    User,
)
from engine.services import GoogleGroupsService, google_groups_service

URL = "/v1/admin/apps/google-drive/groups"
TEAM = "team@example.com"
ANN = ("user", "ann@example.com")
SAM = ("user", "sam@example.com")


@compiles(JSONB, "sqlite")
def _jsonb_as_json(element, compiler, **kw) -> str:
    return "JSON"


class FakeGoogle:
    def __init__(self) -> None:
        self.groups: dict[str, list[dict]] = {}
        self.scope = f"openid email {GOOGLE_GROUPS_SCOPE}"
        self.groups_answer = httpx.Response(200, json={"groups": []})
        self.failing: dict[str, httpx.Response] = {}
        self.requests: list[httpx.Request] = []
        self.revoked: list[str] = []
        self.before_members = lambda: None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/token":
            return httpx.Response(
                200,
                json={
                    "access_token": "access",
                    "refresh_token": "refresh",
                    "expires_in": 3600,
                    "scope": self.scope,
                    "id_token": jwt.encode({"email": "Admin@Example.com"}, "x" * 32),
                },
            )
        if path == "/revoke":
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200)
        if path.endswith("/directory/v1/groups"):
            return self.groups_answer
        self.before_members()
        group = path.split("/")[-2]
        if group in self.failing:
            return self.failing[group]
        if group not in self.groups:
            return httpx.Response(403, json={"error": {"message": "Not Authorized"}})
        # One member on each page.
        page = int(request.url.params.get("pageToken") or 0)
        members = self.groups[group]
        answer = {"members": members[page : page + 1]}
        if page + 1 < len(members):
            answer["nextPageToken"] = str(page + 1)
        return httpx.Response(200, json=answer)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("GOOGLE_DRIVE_CLIENT_ID", "1.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_DRIVE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("CONNECTOR_TOKEN_SECRET", "test-key-that-is-long-enough-for-hs256")
    get_settings.cache_clear()
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    for model in (
        User, Project, ProjectMember, Folder, File, FileAccess, ConnectedSource, AppSetting,
        GroupConnection, AccessGroup, AccessGroupMember,
    ):  # fmt: skip
        model.__table__.create(engine)
    jobs: list[str] = []
    monkeypatch.setattr(
        google_groups_service,
        "get_queue",
        lambda: SimpleNamespace(enqueue=lambda name, payload: jobs.append(name)),
    )
    google = FakeGoogle()
    provider = GoogleGroupsProvider(client=httpx.Client(transport=httpx.MockTransport(google)))
    with Session(engine) as session:
        admin = User(id=uuid4(), email="admin@example.com", is_admin=True)
        session.add(admin)
        session.flush()
        project = Project(id=uuid4(), name="P", slug="p", created_by_user_id=admin.id)
        session.add(project)
        session.commit()
        app = FastAPI()
        app.include_router(router)
        app.include_router(connected_sources_callback_router)
        app.dependency_overrides[get_session] = lambda: session
        app.dependency_overrides[get_google_groups_provider] = lambda: provider
        app.dependency_overrides[current_user] = lambda: UserDTO.model_construct(
            id=admin.id, is_admin=True
        )
        yield SimpleNamespace(
            session=session,
            google=google,
            provider=provider,
            jobs=jobs,
            admin=admin,
            project=project,
            client=TestClient(app, base_url="http://localhost", follow_redirects=False),
            service=GoogleGroupsService(session, provider=provider),
        )
    engine.dispose()


def _share(env, *groups: str) -> None:
    for group in groups:
        file = File(
            id=uuid4(),
            project_id=env.project.id,
            filename="a.md",
            mime_type="text/plain",
            byte_size=1,
            sha256="a" * 64,
            storage_key=str(uuid4()),
            source_type="connector",
        )
        env.session.add(file)
        env.session.flush()
        env.session.add(FileAccess(file_id=file.id, kind="group", value=group))
    env.session.commit()


def _connect(env) -> dict[str, str]:
    """What the page at the end of the popup is told."""
    start = env.client.get(f"{URL}/connect")
    asked = parse_qs(urlparse(start.headers["location"]).query)
    assert asked["scope"] == [f"openid email {GOOGLE_GROUPS_SCOPE}"]
    # Otherwise the answer would also hold the person's access to Drive.
    assert "include_granted_scopes" not in asked
    done = env.client.get(
        "/v1/connectors/google-drive/callback",
        params={"code": "code", "state": asked["state"][0]},
    )
    return {k: v[0] for k, v in parse_qs(urlparse(done.headers["location"]).query).items()}


def _members(env) -> dict[str, set[tuple[str, str]]]:
    found: dict[str, set[tuple[str, str]]] = {}
    for row in env.session.scalars(select(AccessGroupMember)):
        found.setdefault(row.group_email, set()).add((row.kind, row.value))
    return found


def _person(email: str) -> dict:
    return {"type": "USER", "email": email}


# --- Connecting ---


def test_an_admin_connects_groups(env) -> None:
    _share(env, TEAM)
    env.google.groups[TEAM] = [_person("Ann@example.com"), _person("sam@example.com")]
    assert env.client.get(URL).json() == {
        "status": "not_connected",
        "account_email": None,
        "last_error": None,
        "checked_at": None,
        "groups": 1,
        "unreadable_groups": 0,
    }

    assert _connect(env) == {"status": "connected", "for": "groups"}

    assert env.jobs == ["google_groups_job"]
    env.service.refresh()
    state = env.client.get(URL).json()
    assert (state["status"], state["account_email"]) == ("connected", "admin@example.com")
    assert state["checked_at"]
    assert _members(env) == {TEAM: {ANN, SAM}}
    saved = env.session.scalar(select(GroupConnection)).encrypted_credentials
    assert "id_token" not in json.loads(decrypt_text(saved))


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"scope": "openid email"}, "no_group_access"),
        ({"groups_answer": httpx.Response(403, text="Not Authorized")}, "no_group_access"),
        ({"groups_answer": httpx.Response(404, text="Domain not found")}, "no_group_access"),
        ({"groups_answer": httpx.Response(403, text="accessNotConfigured")}, "api_off"),
        ({"groups_answer": httpx.Response(500, text="oops")}, "exchange_failed"),
    ],
)
def test_nothing_is_saved_when_the_account_cannot_read_groups(env, change, reason) -> None:
    vars(env.google).update(change)
    assert _connect(env) == {"status": "error", "for": "groups", "reason": reason}
    assert env.client.get(URL).json()["status"] == "not_connected"
    assert env.jobs == []


def test_only_a_current_admin_can_finish(env) -> None:
    env.admin.is_admin = False
    env.session.commit()
    assert _connect(env)["reason"] == "not_admin"


def test_another_browser_cannot_finish(env) -> None:
    start = env.client.get(f"{URL}/connect")
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    env.client.cookies.clear()
    done = env.client.get(
        "/v1/connectors/google-drive/callback", params={"code": "code", "state": state}
    )
    assert "reason=invalid_state" in done.headers["location"]
    assert not [r for r in env.google.requests if r.url.path == "/token"]


# --- What Google answers ---


def test_members_come_from_all_pages_and_inner_groups(env) -> None:
    env.google.groups[TEAM] = [
        _person("ann@example.com"),
        {"type": "GROUP", "email": "inner@example.com"},
        {"type": "CUSTOMER", "id": "C1"},
        _person("sam@example.com"),
    ]
    found = env.provider.members({"access_token": "t"}, TEAM)
    # A group in the group is no person. Google lists its people too.
    assert found == {ANN, SAM, ("domain", "example.com")}
    assert all(r.url.params["includeDerivedMembership"] == "true" for r in env.google.requests)


def test_a_limit_is_not_taken_for_a_group_of_another_company(env) -> None:
    assert env.provider.members({"access_token": "t"}, "other@company.example") is None
    env.google.failing[TEAM] = httpx.Response(403, text="userRateLimitExceeded")
    with pytest.raises(GoogleDriveAPIError):
        env.provider.members({"access_token": "t"}, TEAM)


# --- Keeping it current ---


def test_people_who_left_and_unused_groups_are_forgotten(env) -> None:
    _share(env, TEAM, "old@example.com", "other@company.example")
    env.google.groups = {
        TEAM: [_person("ann@example.com"), _person("sam@example.com")],
        "old@example.com": [_person("ann@example.com")],
    }
    _connect(env)
    env.service.refresh()
    assert _members(env) == {TEAM: {ANN, SAM}, "old@example.com": {ANN}}
    assert env.service.state().unreadable_groups == 1

    env.google.groups[TEAM].pop()
    old = env.session.scalar(select(FileAccess).where(FileAccess.value == "old@example.com"))
    env.session.delete(old)
    env.session.commit()
    env.service.refresh()
    assert _members(env) == {TEAM: {ANN}}
    assert set(env.session.scalars(select(AccessGroup.email))) == {TEAM, "other@company.example"}


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (httpx.Response(500, text="oops"), "connected"),
        (httpx.Response(403, text="Not Authorized"), "error"),
    ],
)
def test_saved_members_stay_when_google_does_not_answer(env, answer, status) -> None:
    _share(env, TEAM)
    env.google.groups[TEAM] = [_person("ann@example.com")]
    _connect(env)
    env.service.refresh()
    before = env.session.scalar(select(AccessGroup.checked_at))

    env.google.groups_answer = answer
    env.service.refresh()

    assert _members(env) == {TEAM: {ANN}}
    # Not extended, so the files are hidden 7 days after the last answer.
    assert env.session.scalar(select(AccessGroup.checked_at)) == before
    assert env.service.state().status == status


def test_a_check_that_was_overtaken_saves_nothing(env) -> None:
    _share(env, TEAM)
    env.google.groups[TEAM] = [_person("ann@example.com")]
    _connect(env)

    def connect_again() -> None:
        connection = env.session.scalar(select(GroupConnection))
        connection.encrypted_credentials = encrypt_text("{}")
        env.session.commit()

    env.google.before_members = connect_again
    env.service.refresh()
    assert _members(env) == {}


def test_groups_are_checked_every_hour_and_when_a_new_one_appears(env) -> None:
    env.service.enqueue_if_due()
    assert env.jobs == []  # Not connected.
    _connect(env)
    env.service.refresh()
    env.jobs.clear()

    env.service.enqueue_if_due()
    assert env.jobs == []
    _share(env, TEAM)
    env.service.enqueue_if_due()
    assert env.jobs == ["google_groups_job"]

    env.service.refresh()
    env.service.enqueue_if_due()
    assert len(env.jobs) == 1  # Known now, also though it cannot be read.
    connection = env.session.scalar(select(GroupConnection))
    connection.checked_at = datetime.now(timezone.utc) - timedelta(hours=1)
    env.session.commit()
    env.service.enqueue_if_due()
    assert len(env.jobs) == 2


# --- Disconnecting ---


@pytest.mark.parametrize("folder_connected", [False, True])
def test_disconnecting_forgets_all_members(env, folder_connected) -> None:
    _share(env, TEAM)
    env.google.groups[TEAM] = [_person("ann@example.com")]
    _connect(env)
    env.service.refresh()
    if folder_connected:
        env.session.add(
            ConnectedSource(
                project_id=env.project.id,
                owner_user_id=env.admin.id,
                provider="google_drive",
                display_name="Plans",
                encrypted_credentials="x",
            )
        )
        env.session.commit()

    assert env.client.delete(URL).status_code == 204

    assert _members(env) == {}
    assert env.client.get(URL).json()["status"] == "not_connected"
    # Revoking would also end the folder, if the same account connected it.
    assert env.google.revoked == ([] if folder_connected else ["refresh"])
