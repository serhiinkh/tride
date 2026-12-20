"""The Google Drive consent round trip must finish in the browser that started
it (security review S-3, OAuth CSRF)."""

from __future__ import annotations

from datetime import datetime, timezone
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import pytest
from fastapi import Response

import api.routers.projects.connected_sources as connectors
from api.auth.membership import MemberContext, Role
from api.schemas import GoogleDriveAuthorizeRequest
from engine.dto import UserDTO


def test_authorize_sets_lax_nonce_cookie_matching_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connectors, "GoogleDriveProvider", FakeDriveProvider)
    response = Response()

    out = connectors.authorize_google_drive(
        body=GoogleDriveAuthorizeRequest(folder_id="folder-1"),
        response=response,
        member=_member(uuid4()),
    )

    cookie = _set_cookie(response)
    state = parse_qs(urlparse(out.authorization_url).query)["state"][0]
    assert cookie.value == connectors._decode_state(state)["nonce"]
    assert cookie["samesite"].lower() == "lax"
    assert cookie["httponly"]
    assert cookie["path"] == connectors.CONNECTOR_NONCE_PATH


def test_callback_without_nonce_cookie_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    sources, response = _callback(monkeypatch, cookie=None)

    assert "connector_error=invalid_state" in response.headers["location"]
    assert sources.created == []


def test_callback_with_another_browsers_nonce_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sources, response = _callback(monkeypatch, cookie="victims-own-nonce")

    assert "connector_error=invalid_state" in response.headers["location"]
    assert sources.created == []


def test_callback_with_state_missing_nonce_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    sources, response = _callback(monkeypatch, cookie="n-1", state_nonce=None)

    assert "connector_error=invalid_state" in response.headers["location"]
    assert sources.created == []


def test_callback_from_initiating_browser_connects_and_clears_nonce(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sources, response = _callback(monkeypatch, cookie="n-1")

    assert "connected_source=google_drive" in response.headers["location"]
    assert len(sources.created) == 1
    cleared = _set_cookie(response)
    assert cleared.key == connectors.CONNECTOR_NONCE_COOKIE
    assert cleared["max-age"] == "0"


def test_callback_error_param_is_url_encoded() -> None:
    response = connectors.google_drive_callback(
        code=None,
        state=None,
        error="denied&admin=1",
        nonce_cookie=None,
        sources=FakeSources(),
        members=FakeMembers(member=True),
    )

    assert "connector_error=denied%26admin%3D1" in response.headers["location"]


# --- helpers ---


def _callback(
    monkeypatch: pytest.MonkeyPatch,
    *,
    cookie: str | None,
    state_nonce: str | None = "n-1",
):
    monkeypatch.setattr(connectors, "GoogleDriveProvider", FakeDriveProvider)
    payload = {
        "project_id": str(uuid4()),
        "user_id": str(uuid4()),
        "root_external_id": "folder-1",
        "root_name": "Docs",
    }
    if state_nonce is not None:
        payload["nonce"] = state_nonce
    sources = FakeSources()
    response = connectors.google_drive_callback(
        code="auth-code",
        state=connectors._encode_state(payload),
        error=None,
        nonce_cookie=cookie,
        sources=sources,
        members=FakeMembers(member=True),
    )
    return sources, response


def _set_cookie(response: Response):
    jar = SimpleCookie()
    jar.load(response.headers["set-cookie"])
    return jar[connectors.CONNECTOR_NONCE_COOKIE]


def _member(project_id: UUID) -> MemberContext:
    return MemberContext(
        user=UserDTO(
            id=uuid4(),
            email="member@example.com",
            name="Member",
            is_admin=False,
            created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        ),
        project_id=project_id,
        role=Role.member,
    )


class FakeDriveProvider:
    def authorization_url(self, *, state: str) -> str:
        return f"https://accounts.example.com/o/oauth2/auth?state={state}"

    def exchange_code(self, code: str) -> dict[str, str]:
        return {"refresh_token": "r"}


class FakeSources:
    def __init__(self) -> None:
        self.created: list[dict] = []

    def create_google_drive_source(self, **kwargs) -> None:
        self.created.append(kwargs)


class FakeMembers:
    def __init__(self, *, member: bool) -> None:
        self._member = member

    def find(self, project_id: UUID, user_id: UUID) -> object | None:
        return object() if self._member else None
