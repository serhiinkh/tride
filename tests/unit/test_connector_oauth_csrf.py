"""The Google Drive consent round trip must finish in the browser that started
it (security review S-3, OAuth CSRF), and the Drive access it yields stays in
an HttpOnly cookie bound to that user and project (SI-006)."""

from __future__ import annotations

from datetime import datetime, timezone
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlparse
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException, Response

import api.routers.projects.connected_sources as connectors
from api.connector_consent import decode_state, encode_state
from api.routers.auth import logout
from api.schemas import GoogleDriveCreateSourcesRequest
from api.auth.membership import MemberContext, Role
from engine.dto import UserDTO
from engine.services import ConnectedSourceDTO, ConnectedSourceDisconnectForbiddenError


def test_connect_redirects_to_google_with_lax_nonce_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    member = _member(uuid4())

    response = connectors.connect_google_drive(
        member=member, apps=FakeApps(), drive=FakeDriveProvider()
    )

    assert response.status_code == 302
    state = parse_qs(urlparse(response.headers["location"]).query)["state"][0]
    payload = decode_state(state)
    cookie = _cookies(response)[connectors.CONNECTOR_NONCE_COOKIE]
    assert cookie.value == payload["nonce"]
    assert payload["project_id"] == str(member.project_id)
    assert payload["user_id"] == str(member.user.id)
    assert cookie["samesite"].lower() == "lax"
    assert cookie["httponly"]
    assert cookie["path"] == connectors.CONNECTOR_NONCE_PATH


def test_connect_stops_before_google_while_drive_is_off() -> None:
    response = connectors.connect_google_drive(
        member=_member(uuid4()), apps=FakeApps(on=False), drive=FakeDriveProvider()
    )

    assert _done(response) == ("error", "not_configured")
    assert connectors.CONNECTOR_NONCE_COOKIE not in _cookies(response)


def test_callback_without_nonce_cookie_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _callback(monkeypatch, cookie=None)

    assert _done(response) == ("error", "invalid_state")
    assert connectors.DRIVE_GRANT_COOKIE not in _cookies(response)


def test_callback_with_another_browsers_nonce_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = _callback(monkeypatch, cookie="victims-own-nonce")

    assert _done(response) == ("error", "invalid_state")
    assert connectors.DRIVE_GRANT_COOKIE not in _cookies(response)


def test_callback_with_state_missing_nonce_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _callback(monkeypatch, cookie="n-1", state_nonce=None)

    assert _done(response) == ("error", "invalid_state")


def test_callback_for_non_member_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _callback(monkeypatch, cookie="n-1", member=False)

    assert _done(response) == ("error", "not_member")
    assert connectors.DRIVE_GRANT_COOKIE not in _cookies(response)


def test_callback_cancelled_at_google(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _callback(monkeypatch, cookie="n-1", error="access_denied")

    assert _done(response) == ("error", "cancelled")


def test_callback_from_initiating_browser_sets_strict_grant_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = uuid4()
    response = _callback(monkeypatch, cookie="n-1", project_id=project_id)

    assert _done(response) == ("connected", None)
    cookies = _cookies(response)
    grant = cookies[connectors.DRIVE_GRANT_COOKIE]
    assert grant["httponly"]
    assert grant["samesite"].lower() == "strict"
    assert grant["path"] == "/v1/projects"
    assert "refresh-secret" not in grant.value
    assert cookies[connectors.CONNECTOR_NONCE_COOKIE]["max-age"] == "0"


def test_grant_is_bound_to_user_and_project(monkeypatch: pytest.MonkeyPatch) -> None:
    project_id, user_id = uuid4(), uuid4()
    response = _callback(monkeypatch, cookie="n-1", project_id=project_id, user_id=user_id)
    grant = _cookies(response)[connectors.DRIVE_GRANT_COOKIE].value

    owner = _member(project_id, user_id=user_id)
    assert connectors._grant_credentials(grant, owner)["refresh_token"] == "refresh-secret"

    for other in (_member(project_id), _member(uuid4(), user_id=user_id)):
        with pytest.raises(HTTPException) as exc:
            connectors._grant_credentials(grant, other)
        assert exc.value.status_code == 401


def test_folders_without_grant_ask_to_connect_again() -> None:
    with pytest.raises(HTTPException) as exc:
        connectors.list_google_drive_folders(
            member=_member(uuid4()), grant=None, drive=FakeDriveProvider()
        )

    assert exc.value.status_code == 401


def test_connecting_ends_the_temporary_drive_access(monkeypatch: pytest.MonkeyPatch) -> None:
    project_id, user_id = uuid4(), uuid4()
    callback = _callback(monkeypatch, cookie="n-1", project_id=project_id, user_id=user_id)
    response = Response()

    [source] = connectors.create_google_drive_sources(
        body=GoogleDriveCreateSourcesRequest(folders=[{"id": "f1", "name": "Plans"}]),
        response=response,
        member=_member(project_id, user_id=user_id),
        sources=FakeSources(project_id, user_id),
        grant=_cookies(callback)[connectors.DRIVE_GRANT_COOKIE].value,
    )

    assert source.can_disconnect
    _assert_grant_cleared(response)


def test_signing_out_ends_the_temporary_drive_access() -> None:
    response = Response()

    logout(response)

    _assert_grant_cleared(response)


def test_members_see_and_get_refused_what_they_cannot_disconnect() -> None:
    project_id = uuid4()
    member = _member(project_id)
    sources = FakeSources(project_id, uuid4())

    [source] = connectors.list_connected_sources(member=member, sources=sources, browser=NO_FILES)
    assert not source.can_disconnect
    with pytest.raises(HTTPException) as exc:
        connectors.disconnect_connected_source(uuid4(), member=member, sources=sources)
    assert exc.value.status_code == 403

    owner = MemberContext(user=member.user, project_id=project_id, role=Role.owner)
    [source] = connectors.list_connected_sources(member=owner, sources=sources, browser=NO_FILES)
    assert source.can_disconnect


# --- helpers ---

NO_FILES = SimpleNamespace(visible_source_ids=lambda project_id: set())


def _assert_grant_cleared(response: Response) -> None:
    cookie = _cookies(response)[connectors.DRIVE_GRANT_COOKIE]
    assert (cookie.value, cookie["max-age"], cookie["path"]) == ("", "0", "/v1/projects")


class FakeSources:
    def __init__(self, project_id: UUID, owner_user_id: UUID) -> None:
        now = datetime(2026, 12, 24, tzinfo=timezone.utc)
        self.source = ConnectedSourceDTO(
            id=uuid4(),
            project_id=project_id,
            owner_user_id=owner_user_id,
            provider="google_drive",
            display_name="Plans",
            status="active",
            root_external_id="f1",
            root_name="Plans",
            scopes=[],
            last_sync_at=None,
            next_sync_at=None,
            last_error=None,
            created_at=now,
            updated_at=now,
        )

    def list(self, project_id: UUID) -> list[ConnectedSourceDTO]:
        return [self.source]

    def create_google_drive_sources(self, **_) -> list[ConnectedSourceDTO]:
        return [self.source]

    def disconnect(self, project_id, source_id, *, actor, is_project_owner) -> None:
        if not is_project_owner and actor.user_id != self.source.owner_user_id:
            raise ConnectedSourceDisconnectForbiddenError("no")


def _callback(
    monkeypatch: pytest.MonkeyPatch,
    *,
    cookie: str | None,
    state_nonce: str | None = "n-1",
    member: bool = True,
    error: str | None = None,
    project_id: UUID | None = None,
    user_id: UUID | None = None,
):
    payload = {"project_id": str(project_id or uuid4()), "user_id": str(user_id or uuid4())}
    if state_nonce is not None:
        payload["nonce"] = state_nonce
    return connectors.google_drive_callback(
        code="auth-code",
        state=encode_state(payload),
        error=error,
        nonce_cookie=cookie,
        members=FakeMembers(member=member),
        drive=FakeDriveProvider(),
    )


def _done(response) -> tuple[str, str | None]:
    url = urlparse(response.headers["location"])
    assert url.path == "/connectors/google-drive/done"
    params = parse_qs(url.query)
    return params["status"][0], params.get("reason", [None])[0]


def _cookies(response) -> dict:
    jar = SimpleCookie()
    for header in response.headers.getlist("set-cookie"):
        jar.load(header)
    return dict(jar)


def _member(project_id: UUID, *, user_id: UUID | None = None) -> MemberContext:
    return MemberContext(
        user=UserDTO(
            id=user_id or uuid4(),
            email="member@example.com",
            name="Member",
            is_admin=False,
            created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        ),
        project_id=project_id,
        role=Role.member,
    )


class FakeApps:
    def __init__(self, on: bool = True) -> None:
        self._on = on

    def google_drive_is_on(self) -> bool:
        return self._on


class FakeDriveProvider:
    def authorization_url(self, *, state: str) -> str:
        return f"https://accounts.example.com/o/oauth2/auth?state={state}"

    def exchange_code(self, code: str) -> dict[str, str]:
        return {"access_token": "a", "refresh_token": "refresh-secret"}


class FakeMembers:
    def __init__(self, *, member: bool) -> None:
        self._member = member

    def find(self, project_id: UUID, user_id: UUID) -> object | None:
        return object() if self._member else None


class _RecordingSources:
    def __init__(self) -> None:
        self.released: list[tuple[UUID, dict]] = []

    def release_unused_google_drive_access(self, *, user_id: UUID, credentials: dict) -> None:
        self.released.append((user_id, credentials))


def test_cancelling_releases_only_a_grant_for_this_user_and_project() -> None:
    member = _member(uuid4())
    credentials = {"refresh_token": "r"}

    def cancel(user_id: UUID, project_id: UUID) -> tuple[list, bool]:
        grant = connectors._encode_credential_token(
            {
                "project_id": str(project_id),
                "user_id": str(user_id),
                "encrypted_credentials": connectors.encrypt_text(
                    connectors._json_dumps(credentials)
                ),
            }
        )
        sources, response = _RecordingSources(), Response()
        connectors.cancel_google_drive_grant(
            response=response, member=member, sources=sources, grant=grant
        )
        return sources.released, connectors.DRIVE_GRANT_COOKIE in _cookies(response)

    assert cancel(member.user.id, member.project_id) == ([(member.user.id, credentials)], True)
    # Another project's folder browser may still need its grant.
    assert cancel(member.user.id, uuid4()) == ([], False)
    assert cancel(uuid4(), member.project_id) == ([], False)


def test_cancelling_without_a_grant_does_nothing() -> None:
    sources = _RecordingSources()

    connectors.cancel_google_drive_grant(
        response=Response(), member=_member(uuid4()), sources=sources, grant=None
    )

    assert sources.released == []
