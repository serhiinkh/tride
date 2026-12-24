"""Members can archive, but only project owners can delete for good (D-064)."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.auth.cookie import current_user
from api.dependencies import (
    get_file_service,
    get_folder_service,
    get_project_member_repository,
    get_project_repository,
)
from api.routers.projects import files_router, folders_router


@pytest.mark.parametrize("kind", ["files", "folders"])
@pytest.mark.parametrize(("role", "status"), [("owner", 204), ("member", 403), (None, 404)])
def test_only_owners_can_delete(kind: str, role: str | None, status: int) -> None:
    project = SimpleNamespace(id=uuid4())
    deleted: list = []
    service = SimpleNamespace(delete=lambda *args, **kwargs: deleted.append(kind))
    app = FastAPI()
    app.include_router(files_router)
    app.include_router(folders_router)
    app.dependency_overrides = {
        current_user: lambda: SimpleNamespace(id=uuid4()),
        get_project_repository: lambda: SimpleNamespace(get_by_ref=lambda _: project),
        get_project_member_repository: lambda: SimpleNamespace(
            find=lambda *_: SimpleNamespace(role=role) if role else None
        ),
        get_file_service: lambda: service,
        get_folder_service: lambda: service,
    }

    response = TestClient(app).delete(f"/v1/projects/{project.id}/{kind}/{uuid4()}")

    assert response.status_code == status
    assert deleted == ([kind] if status == 204 else [])
