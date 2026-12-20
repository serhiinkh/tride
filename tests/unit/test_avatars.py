from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from api.auth.cookie import current_user
from api.dependencies import get_avatar_service
from api.routers.avatars import router
from api.services.avatar_service import (
    AvatarService,
    InvalidAvatarError,
    MAX_UPLOAD_BYTES,
    thumbnail,
)


def png():
    out = BytesIO()
    Image.new("RGB", (250, 140), "red").save(out, format="PNG")
    return out.getvalue()


def test_thumbnail_reencodes_and_resizes():
    with Image.open(BytesIO(thumbnail(png()))) as image:
        assert image.size == (128, 128)
        assert image.format == "WEBP"
        assert not image.getexif()


@pytest.mark.parametrize("data", [b"", b"<svg></svg>", b"fake png", b"x" * (MAX_UPLOAD_BYTES + 1)])
def test_invalid_avatar_is_rejected(data):
    with pytest.raises(InvalidAvatarError):
        thumbnail(data)


def service():
    svc = object.__new__(AvatarService)
    svc.session = Mock()
    svc.repo = Mock()
    svc.storage = Mock()
    return svc


def test_upload_keeps_assets_separate_and_replaces_after_commit():
    svc = service()
    owner = uuid4()
    row = SimpleNamespace(avatar_version="old", avatar_url="updated")
    svc.repo.get.return_value = row
    assert svc.update("projects", owner, png()) == "updated"
    key, data, mime = svc.storage.put.call_args.args
    assert key.startswith(f"avatars/projects/{owner}/")
    assert mime == "image/webp"
    assert row.avatar_version != "old"
    svc.repo.get.assert_called_once_with("projects", owner, lock=True)
    svc.session.commit.assert_called_once()
    svc.storage.delete.assert_called_once_with(f"avatars/projects/{owner}/old.webp")


def test_failed_commit_rolls_back_and_removes_new_object():
    svc = service()
    svc.repo.get.return_value = SimpleNamespace(avatar_version="old")
    svc.session.commit.side_effect = RuntimeError("commit failed")
    with pytest.raises(RuntimeError):
        svc.update("users", uuid4(), png())
    svc.session.rollback.assert_called_once()
    svc.storage.delete.assert_called_once_with(svc.storage.put.call_args.args[0])


def test_foreign_user_cannot_fetch_or_validate_cached_avatar():
    svc = service()
    svc.repo.can_view_user.return_value = False
    with pytest.raises(LookupError):
        svc.read("users", uuid4(), uuid4().hex, uuid4())
    svc.storage.get.assert_not_called()


def test_stale_avatar_version_is_not_served():
    svc = service()
    svc.repo.get.return_value = SimpleNamespace(avatar_version="current")
    with pytest.raises(LookupError):
        svc.read("projects", uuid4(), "old", uuid4())
    svc.storage.get.assert_not_called()


def test_remove_clears_reference_and_deletes_asset():
    svc = service()
    row = SimpleNamespace(avatar_version="old", avatar_url=None)
    svc.repo.get.return_value = row
    owner = uuid4()
    assert svc.update("users", owner, None) is None
    assert row.avatar_version is None
    svc.storage.put.assert_not_called()
    svc.storage.delete.assert_called_once_with(f"avatars/users/{owner}/old.webp")


def test_cached_image_is_private_and_checks_auth_before_304():
    app = FastAPI()
    app.include_router(router)
    user_id, version = uuid4(), uuid4()
    svc = Mock()
    svc.read.return_value = b"webp"
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(id=user_id)
    app.dependency_overrides[get_avatar_service] = lambda: svc
    client = TestClient(app)
    url = f"/v1/users/{user_id}/avatar/{version.hex}"
    result = client.get(url)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "private, max-age=300"
    assert result.headers["vary"] == "Cookie"
    assert result.headers["content-type"] == "image/webp"
    assert client.get(url, headers={"If-None-Match": result.headers["etag"]}).status_code == 304
    svc.read.side_effect = LookupError()
    assert client.get(url, headers={"If-None-Match": result.headers["etag"]}).status_code == 404


def test_upload_requires_authentication():
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    assert (
        client.post("/v1/me/avatar", files={"file": ("test.png", png(), "image/png")}).status_code
        == 401
    )


@pytest.mark.parametrize("role, expected", [("member", 403), (None, 404), ("owner", 200)])
def test_project_avatar_requires_owner(role, expected):
    from api.dependencies import get_project_repository, get_project_member_repository

    app = FastAPI()
    app.include_router(router)
    project_id, user_id = uuid4(), uuid4()
    projects, members, svc = Mock(), Mock(), Mock()
    projects.get_by_ref.return_value = SimpleNamespace(id=project_id)
    members.find.return_value = SimpleNamespace(role=role) if role else None
    svc.update.return_value = "/avatar/example"
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(id=user_id)
    app.dependency_overrides[get_project_repository] = lambda: projects
    app.dependency_overrides[get_project_member_repository] = lambda: members
    app.dependency_overrides[get_avatar_service] = lambda: svc
    result = TestClient(app).post(
        f"/v1/projects/{project_id}/avatar", files={"file": ("image.png", png(), "image/png")}
    )
    assert result.status_code == expected
    if expected != 200:
        svc.update.assert_not_called()
    else:
        assert svc.update.call_args.args[0:2] == ("projects", project_id)


def test_pixel_limit_is_checked_before_thumbnail(monkeypatch):
    monkeypatch.setattr("api.services.avatar_service.MAX_PIXELS", 100)
    with pytest.raises(InvalidAvatarError, match="16 million"):
        thumbnail(png())
