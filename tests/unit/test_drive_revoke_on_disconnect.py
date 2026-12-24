"""Disconnecting a user's last Google Drive source revokes Tride's access at
Google. Revoking ends the whole grant, so it waits while any other source of
that user still relies on it."""

from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from engine.connectors.crypto import encrypt_text
from engine.connectors.google_drive import GoogleDriveProvider
from engine.services import (
    Actor,
    ConnectedSourceDisconnectForbiddenError,
    ConnectedSourceService,
)


class FakeProvider:
    def __init__(self, result: bool | Exception = True) -> None:
        self.result = result
        self.revoked: list[dict] = []

    def revoke(self, credentials: dict) -> bool:
        self.revoked.append(credentials)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _service(*, remaining: int, provider: FakeProvider, credentials: dict | None):
    source = SimpleNamespace(
        id=uuid4(),
        owner_user_id=uuid4(),
        provider="google_drive",
        encrypted_credentials=encrypt_text(json.dumps(credentials)) if credentials else None,
    )
    deleted: list = []
    service = ConnectedSourceService.__new__(ConnectedSourceService)
    service._session = SimpleNamespace(commit=lambda: None)
    service._sources = SimpleNamespace(
        get=lambda project_id, source_id: source,
        delete=deleted.append,
        count_owned=lambda *, owner_user_id, provider: remaining,
    )
    service._items = SimpleNamespace(list_by_source=lambda source_id: [])
    service._changes = SimpleNamespace(record=lambda project_id, actor, *changes: None)
    service._providers = {"google_drive": provider}
    return service, source, deleted


def test_last_source_revokes_access() -> None:
    provider = FakeProvider()
    service, source, deleted = _service(
        remaining=0, provider=provider, credentials={"refresh_token": "r"}
    )

    service.disconnect(uuid4(), source.id, actor=Actor.web(uuid4()), is_project_owner=True)

    assert deleted == [source]
    assert provider.revoked == [{"refresh_token": "r"}]


def test_other_sources_keep_access() -> None:
    provider = FakeProvider()
    service, source, deleted = _service(
        remaining=1, provider=provider, credentials={"refresh_token": "r"}
    )

    service.disconnect(uuid4(), source.id, actor=Actor.web(uuid4()), is_project_owner=True)

    assert deleted == [source]
    assert provider.revoked == []


def test_revocation_failure_does_not_block_disconnect() -> None:
    for result in (False, RuntimeError("google down")):
        provider = FakeProvider(result)
        service, source, deleted = _service(
            remaining=0, provider=provider, credentials={"refresh_token": "r"}
        )

        service.disconnect(uuid4(), source.id, actor=Actor.web(uuid4()), is_project_owner=True)

        assert deleted == [source]


def test_source_without_credentials_is_not_revoked() -> None:
    provider = FakeProvider()
    service, source, _ = _service(remaining=0, provider=provider, credentials=None)

    service.disconnect(uuid4(), source.id, actor=Actor.web(uuid4()), is_project_owner=True)

    assert provider.revoked == []


def test_only_owners_and_the_connecting_person_can_disconnect() -> None:
    provider = FakeProvider()
    service, source, deleted = _service(
        remaining=0, provider=provider, credentials={"refresh_token": "r"}
    )

    with pytest.raises(ConnectedSourceDisconnectForbiddenError):
        service.disconnect(uuid4(), source.id, actor=Actor.web(uuid4()), is_project_owner=False)
    assert (deleted, provider.revoked) == ([], [])

    service.disconnect(
        uuid4(), source.id, actor=Actor.web(source.owner_user_id), is_project_owner=False
    )
    assert deleted == [source]


def _drive(status: int, body: str = "") -> tuple[GoogleDriveProvider, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, text=body)

    return GoogleDriveProvider(
        client=httpx.Client(transport=httpx.MockTransport(handler))
    ), requests


def test_revoke_posts_refresh_token_to_google() -> None:
    provider, requests = _drive(200)

    assert provider.revoke({"refresh_token": "r", "access_token": "a"}) is True
    assert str(requests[0].url) == "https://oauth2.googleapis.com/revoke"
    assert requests[0].content == b"token=r"


def test_already_invalid_token_counts_as_revoked() -> None:
    provider, _ = _drive(400, '{"error": "invalid_token"}')

    assert provider.revoke({"refresh_token": "r"}) is True


def test_other_google_errors_report_failure() -> None:
    provider, _ = _drive(503, "unavailable")

    assert provider.revoke({"refresh_token": "r"}) is False
