"""Removed project members must lose MCP access (security review S-1)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from mcp.server.auth.provider import TokenError

from api.auth import oauth_provider
from api.auth.oauth_provider import TrideOAuthProvider, TrideRefreshToken
from api.services.project_service import ProjectService


def test_access_token_works_for_member(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _token_row()
    _install_fakes(monkeypatch, row, members={(row.project_id, row.user_id)})

    token = asyncio.run(_provider().load_access_token("raw"))

    assert token is not None
    assert token.project_id == row.project_id


def test_access_token_rejected_after_member_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _token_row()
    _install_fakes(monkeypatch, row, members=set())

    assert asyncio.run(_provider().load_access_token("raw")) is None


def test_refresh_token_not_loaded_after_member_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _token_row()
    _install_fakes(monkeypatch, row, members=set())

    client = SimpleNamespace(client_id=row.client_id)
    assert asyncio.run(_provider().load_refresh_token(client, "raw")) is None


def test_refresh_exchange_revokes_and_fails_after_member_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _token_row()
    session = _install_fakes(monkeypatch, row, members=set())
    issued: list[object] = []
    monkeypatch.setattr(oauth_provider, "_issue_token_pair", lambda *a, **k: issued.append(k))
    refresh = TrideRefreshToken(
        token="raw",
        client_id=row.client_id,
        scopes=row.scopes,
        expires_at=None,
        user_id=row.user_id,
        project_id=row.project_id,
        resource=None,
    )

    with pytest.raises(TokenError) as exc:
        asyncio.run(
            _provider().exchange_refresh_token(
                SimpleNamespace(client_id=row.client_id), refresh, row.scopes
            )
        )

    assert exc.value.error == "invalid_grant"
    assert row.revoked_at is not None
    assert session.commits == 1
    assert issued == []


def test_remove_member_revokes_their_project_tokens() -> None:
    project_id = uuid4()
    user_id = uuid4()
    calls: list[tuple[UUID, UUID]] = []
    service = ProjectService.__new__(ProjectService)
    service._session = SimpleNamespace(commit=lambda: None)
    service._members = SimpleNamespace(
        find=lambda p, u: SimpleNamespace(role="member"),
        delete=lambda membership: None,
    )
    service._oauth_tokens = SimpleNamespace(
        revoke_for_member=lambda *, user_id, project_id: calls.append((user_id, project_id))
    )
    service._sources = SimpleNamespace(
        pause_owned_by=lambda **kwargs: 0, list_with_access=lambda *args, **kwargs: []
    )
    service._connector_access = SimpleNamespace(
        stored_access=lambda sources: [], release=lambda accesses: None
    )

    service.remove_member(project_id=project_id, user_id=user_id)

    assert calls == [(user_id, project_id)]


# --- fakes ---


def _provider() -> TrideOAuthProvider:
    return TrideOAuthProvider.__new__(TrideOAuthProvider)


def _token_row() -> SimpleNamespace:
    return SimpleNamespace(
        client_id="client-1",
        user_id=uuid4(),
        project_id=uuid4(),
        scopes=["search:read", "files:read", "files:write"],
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        resource=None,
        revoked_at=None,
        last_used_at=None,
    )


class FakeSession:
    def __init__(self, row: SimpleNamespace) -> None:
        self._row = row
        self.commits = 0

    def __enter__(self) -> "FakeSession":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def scalars(self, _stmt: object) -> SimpleNamespace:
        return SimpleNamespace(first=lambda: self._row)

    def execute(self, _stmt: object) -> None:
        return None

    def commit(self) -> None:
        self.commits += 1


def _install_fakes(
    monkeypatch: pytest.MonkeyPatch,
    row: SimpleNamespace,
    *,
    members: set[tuple[UUID, UUID]],
) -> FakeSession:
    session = FakeSession(row)
    monkeypatch.setattr(oauth_provider, "get_sessionmaker", lambda: lambda: session)

    class FakeMembers:
        def __init__(self, _session: object) -> None:
            pass

        def find(self, project_id: UUID, user_id: UUID) -> object | None:
            return object() if (project_id, user_id) in members else None

    monkeypatch.setattr(oauth_provider, "ProjectMemberRepository", FakeMembers)
    return session
