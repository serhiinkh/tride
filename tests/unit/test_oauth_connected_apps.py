from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

from starlette.testclient import TestClient

from api.main import create_app
from api.auth.oauth_provider import OAuthConnectedAppDTO, OAuthRequestNotFoundError
from api.routers import oauth as oauth_router
from engine.dto import UserDTO


def test_connected_apps_can_be_listed_and_revoked(monkeypatch) -> None:
    user_id = uuid4()
    project_id = uuid4()
    grant_id = uuid4()
    revoked: list[tuple[UUID, ...] | tuple[UUID, str, UUID]] = []

    class FakeConnectedAppService:
        def __init__(self, session) -> None:
            self.session = session

        def list(self, user_id_arg: UUID) -> list[OAuthConnectedAppDTO]:
            assert user_id_arg == user_id
            return [
                OAuthConnectedAppDTO(
                    id=grant_id,
                    client_id="client-1",
                    client_name="Codex",
                    project_id=project_id,
                    project_slug="tride",
                    project_name="Tride",
                    scopes=["search:read", "files:read", "files:write"],
                    granted_at=datetime(2026, 5, 16, tzinfo=timezone.utc),
                    expires_at=datetime(2026, 6, 15, tzinfo=timezone.utc),
                    last_used_at=None,
                )
            ]

        def revoke(self, user_id_arg: UUID, client_id: str, project_id_arg: UUID) -> None:
            revoked.append((user_id_arg, client_id, project_id_arg))

        def revoke_grant(self, user_id_arg: UUID, grant_id_arg: UUID) -> None:
            revoked.append((user_id_arg, grant_id_arg))

    monkeypatch.setattr(oauth_router, "OAuthConnectedAppService", FakeConnectedAppService)
    app = create_app()
    app.dependency_overrides[oauth_router.current_user] = lambda: _user(user_id)
    app.dependency_overrides[oauth_router.get_session] = lambda: object()

    try:
        with TestClient(app) as client:
            response = client.get("/v1/oauth/connected-apps")
            assert response.status_code == 200
            assert response.json() == [
                {
                    "id": str(grant_id),
                    "client_id": "client-1",
                    "client_name": "Codex",
                    "project_id": str(project_id),
                    "project_slug": "tride",
                    "project_name": "Tride",
                    "scopes": ["search:read", "files:read", "files:write"],
                    "granted_at": "2026-05-16T00:00:00+00:00",
                    "expires_at": "2026-06-15T00:00:00+00:00",
                    "last_used_at": None,
                }
            ]

            response = client.delete(f"/v1/oauth/connected-apps/client-1/projects/{project_id}")
            assert response.status_code == 204
            response = client.delete(f"/v1/oauth/connected-apps/{grant_id}")
            assert response.status_code == 204
            assert revoked == [(user_id, "client-1", project_id), (user_id, grant_id)]
    finally:
        app.dependency_overrides.clear()


def test_revoke_connected_app_returns_404_when_grant_is_missing(monkeypatch) -> None:
    user_id = uuid4()
    project_id = uuid4()

    class FakeConnectedAppService:
        def __init__(self, session) -> None:
            self.session = session

        def revoke(self, user_id_arg: UUID, client_id: str, project_id_arg: UUID) -> None:
            raise OAuthRequestNotFoundError(client_id)

    monkeypatch.setattr(oauth_router, "OAuthConnectedAppService", FakeConnectedAppService)
    app = create_app()
    app.dependency_overrides[oauth_router.current_user] = lambda: _user(user_id)
    app.dependency_overrides[oauth_router.get_session] = lambda: object()

    try:
        with TestClient(app) as client:
            response = client.delete(f"/v1/oauth/connected-apps/client-1/projects/{project_id}")
            assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def _user(user_id: UUID) -> UserDTO:
    return UserDTO(
        id=user_id,
        email="admin@example.com",
        name="Admin",
        is_admin=True,
        created_at=datetime(2026, 5, 16, tzinfo=timezone.utc),
    )
