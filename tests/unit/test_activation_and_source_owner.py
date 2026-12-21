"""Activation tokens are stored hashed (security review S-6) and Drive sources
stop syncing when their owner leaves the project (S-10)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

import api.routers.projects.connected_sources as connectors
from api.auth.membership import MemberContext, Role
from api.services.auth_service import AuthService
from api.services.project_service import ProjectService
from engine.auth.activation import hash_activation_token
from engine.dto import UserDTO
from engine.repositories.connected_source_repository import OWNER_LEFT_REASON, PAUSED_STATUS
from engine.services import ConnectedSourceOwnerRemovedError, ConnectedSourceService

# --- S-6: hashed activation tokens ---


def test_invite_stores_only_the_token_hash() -> None:
    added: list[object] = []
    service = _auth_service(add=added.append)

    _, token = service.invite(email="new@example.com")

    row = added[0]
    assert row.activation_token is None
    assert row.activation_token_hash == hash_activation_token(token)
    assert token not in (row.activation_token_hash or "")


def test_regenerate_replaces_hash_and_clears_legacy_plaintext() -> None:
    user = SimpleNamespace(
        id=uuid4(),
        activated_at=None,
        activation_token="legacy-plaintext",
        activation_token_hash="old-hash",
        activation_token_expires_at=None,
        email="pending@example.com",
    )
    service = _auth_service(find_by_id=lambda _id: user)

    token = service.regenerate_activation_token(user_id=user.id)

    assert user.activation_token is None
    assert user.activation_token_hash == hash_activation_token(token)


def test_activate_clears_both_token_columns() -> None:
    user = SimpleNamespace(
        id=uuid4(),
        email="pending@example.com",
        name=None,
        is_admin=False,
        avatar_version=None,
        created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        password_hash=None,
        activated_at=None,
        activation_token=None,
        activation_token_hash=hash_activation_token("tok"),
        activation_token_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    service = _auth_service(find_by_activation_token=lambda _t: user)

    service.activate(token="tok", password="correct horse battery", name="Pat")

    assert user.activation_token is None
    assert user.activation_token_hash is None
    assert user.activated_at is not None


def test_hash_is_stable_sha256_hex() -> None:
    digest = hash_activation_token("abc")

    assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert len(digest) == 64


# --- S-10: sources pause when their owner leaves ---


def test_remove_member_pauses_their_sources() -> None:
    project_id, user_id = uuid4(), uuid4()
    paused: list[dict] = []
    service = ProjectService.__new__(ProjectService)
    service._session = SimpleNamespace(commit=lambda: None)
    service._members = SimpleNamespace(
        find=lambda p, u: SimpleNamespace(role="member"), delete=lambda m: None
    )
    service._oauth_tokens = SimpleNamespace(revoke_for_member=lambda **kwargs: 0)
    service._sources = SimpleNamespace(pause_owned_by=lambda **kwargs: paused.append(kwargs))

    service.remove_member(project_id=project_id, user_id=user_id)

    assert paused == [
        {"project_id": project_id, "owner_user_id": user_id, "reason": OWNER_LEFT_REASON}
    ]


def test_manual_sync_refused_and_paused_when_owner_left() -> None:
    source = _source()
    service, session, queue = _source_service(source, owner_is_member=False)

    with pytest.raises(ConnectedSourceOwnerRemovedError):
        service.enqueue_sync(source.project_id, source.id)

    assert source.status == PAUSED_STATUS
    assert source.last_error == OWNER_LEFT_REASON
    assert queue.enqueued == []
    assert session.commits == 1


def test_manual_sync_allowed_when_owner_is_member() -> None:
    source = _source(status=PAUSED_STATUS)
    service, _, queue = _source_service(source, owner_is_member=True)

    service.enqueue_sync(source.project_id, source.id)

    assert source.status == "syncing"
    assert queue.enqueued == [
        ("connected_source_sync_job", {"connected_source_id": str(source.id)})
    ]


def test_background_sync_never_uses_departed_owner_credentials() -> None:
    source = _source()
    provider = ExplodingProvider()
    service, _, _ = _source_service(source, owner_is_member=False, provider=provider)

    service.sync_source(source.id)

    assert source.status == PAUSED_STATUS
    assert provider.calls == 0


def test_sync_route_maps_owner_removed_to_409() -> None:
    class Refusing:
        def enqueue_sync(self, project_id: UUID, source_id: UUID):
            raise ConnectedSourceOwnerRemovedError(OWNER_LEFT_REASON)

    with pytest.raises(HTTPException) as exc:
        connectors.sync_connected_source(source_id=uuid4(), member=_member(), sources=Refusing())

    assert exc.value.status_code == 409
    assert "left the project" in exc.value.detail


# --- helpers ---


def _auth_service(**users: object) -> AuthService:
    def add(row: object) -> None:
        row.id = uuid4()
        row.created_at = datetime(2026, 12, 21, tzinfo=timezone.utc)
        row.avatar_version = None
        if "add" in users:
            users["add"](row)

    service = AuthService.__new__(AuthService)
    service._session = SimpleNamespace(commit=lambda: None)
    service._users = SimpleNamespace(
        find_by_email=lambda _email: None,
        add=add,
        find_by_id=users.get("find_by_id"),
        find_by_activation_token=users.get("find_by_activation_token"),
    )
    return service


def _source(status: str = "active") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        owner_user_id=uuid4(),
        provider="google_drive",
        root_external_id="folder-1",
        status=status,
        last_error=None,
        updated_at=None,
    )


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    def commit(self) -> None:
        self.commits += 1


class FakeQueue:
    def __init__(self) -> None:
        self.enqueued: list[tuple[str, dict]] = []

    def enqueue(self, name: str, payload: dict) -> None:
        self.enqueued.append((name, payload))


class ExplodingProvider:
    def __init__(self) -> None:
        self.calls = 0

    def __getattr__(self, name: str):
        def call(*args, **kwargs):
            self.calls += 1
            raise AssertionError(f"provider.{name} must not be called")

        return call


def _source_service(source, *, owner_is_member: bool, provider: object | None = None):
    session = FakeSession()
    queue = FakeQueue()
    service = ConnectedSourceService.__new__(ConnectedSourceService)
    service._session = session
    service._queue = queue
    service._providers = {"google_drive": provider or ExplodingProvider()}
    service._sources = SimpleNamespace(
        get=lambda project_id, source_id: source, get_by_id=lambda source_id: source
    )
    service._members = SimpleNamespace(
        find=lambda project_id, user_id: object() if owner_is_member else None
    )
    service._to_dto = lambda row: row
    return service, session, queue


def _member() -> MemberContext:
    return MemberContext(
        user=UserDTO(
            id=uuid4(),
            email="member@example.com",
            name="Member",
            is_admin=False,
            created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        ),
        project_id=uuid4(),
        role=Role.member,
    )
