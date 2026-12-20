from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.auth.cookie import current_user
from api.dependencies import get_auth_service
from api.routers.auth import router
from api.schemas import ProfileUpdate
from api.services.auth_service import AuthService, UserNotFoundError


def test_profile_trims_and_keeps_unicode():
    assert ProfileUpdate(name="  Zoë 王  ").name == "Zoë 王"


@pytest.mark.parametrize("name", ["", "   ", "x" * 256, None])
def test_invalid_names_rejected(name):
    with pytest.raises(ValidationError):
        ProfileUpdate(name=name)


def test_profile_cannot_change_identity_or_permissions():
    with pytest.raises(ValidationError):
        ProfileUpdate(name="Alice", email="other@example.com", is_admin=True)


def test_service_only_updates_name():
    uid = uuid4()
    row = SimpleNamespace(
        id=uid,
        name="Old",
        email="alice@example.com",
        is_admin=False,
        created_at=datetime.now(timezone.utc),
        avatar_url="/avatar/version",
        password_hash="unchanged",
    )
    svc = object.__new__(AuthService)
    svc._session = Mock()
    svc._users = Mock()
    svc._users.find_by_id.return_value = row
    result = svc.update_profile(uid, name="  Alice  ")
    assert result.name == "Alice"
    assert row.email == "alice@example.com"
    assert row.password_hash == "unchanged"
    assert row.avatar_url == "/avatar/version"
    assert not row.is_admin
    svc._users.find_by_id.assert_called_once_with(uid)
    svc._session.commit.assert_called_once()


def test_missing_user_rejected():
    svc = object.__new__(AuthService)
    svc._session = Mock()
    svc._users = Mock()
    svc._users.find_by_id.return_value = None
    with pytest.raises(UserNotFoundError):
        svc.update_profile(uuid4(), name="Alice")
    svc._session.commit.assert_not_called()


def test_route_uses_authenticated_user_and_requires_session():
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    assert client.patch("/v1/auth/me", json={"name": "Alice"}).status_code == 401
    uid = uuid4()
    user = SimpleNamespace(
        id=uid,
        name="Alice",
        email="alice@example.com",
        is_admin=False,
        created_at=datetime.now(timezone.utc),
        avatar_url=None,
    )
    svc = Mock()
    svc.update_profile.return_value = user
    app.dependency_overrides[current_user] = lambda: user
    app.dependency_overrides[get_auth_service] = lambda: svc
    result = client.patch("/v1/auth/me", json={"name": "  Alice  "})
    assert result.status_code == 200
    assert result.json()["name"] == "Alice"
    svc.update_profile.assert_called_once_with(uid, name="Alice")
    assert (
        client.patch("/v1/auth/me", json={"name": "Alice", "id": str(uuid4())}).status_code == 422
    )
