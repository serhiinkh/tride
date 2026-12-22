from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

import api.routers.projects.suggested_updates as suggested_updates_router
from api.auth.membership import MemberContext, Role
from api.dto import SuggestedUpdateDTO
from api.schemas import SuggestedUpdateCreate, SuggestedUpdateStatusUpdate
from api.services import FileConflictError, SuggestedUpdateNotFoundError
from engine.dto import UserDTO
from engine.services import Actor


def test_create_suggested_update_routes_to_authorized_project() -> None:
    project_id = uuid4()
    member = _member(project_id)
    file_id = uuid4()
    service = FakeSuggestedUpdateService(
        suggested_update=_suggested_update(project_id=project_id, file_id=file_id)
    )

    response = suggested_updates_router.create_suggested_update(
        body=SuggestedUpdateCreate(
            target_file_id=file_id,
            title="Conflict",
            problem="Two files disagree.",
            patch="--- a/x.md\n+++ b/x.md\n@@ -1 +1 @@\n-old\n+new\n",
            citations=[{"chunk_id": "chunk-1"}],
        ),
        member=member,
        suggested_updates=service,
    )

    assert response.target_file_id == file_id
    assert response.status == "open"
    assert service.create_args == {
        "project_id": project_id,
        "target_file_id": file_id,
        "title": "Conflict",
        "problem": "Two files disagree.",
        "patch": "--- a/x.md\n+++ b/x.md\n@@ -1 +1 @@\n-old\n+new\n",
        "rationale": None,
        "citations": [{"chunk_id": "chunk-1"}],
        "source_user_id": member.user.id,
    }


def test_create_suggested_update_returns_404_for_missing_target_file() -> None:
    service = FakeSuggestedUpdateService(create_error=SuggestedUpdateNotFoundError("missing"))

    with pytest.raises(HTTPException) as exc:
        suggested_updates_router.create_suggested_update(
            body=SuggestedUpdateCreate(
                target_file_id=uuid4(),
                title="Conflict",
                problem="Missing file.",
                patch="--- a/x.md\n+++ b/x.md\n@@ -1 +1 @@\n-old\n+new\n",
            ),
            member=_member(uuid4()),
            suggested_updates=service,
        )

    assert exc.value.status_code == 404


def test_update_suggested_update_status_returns_updated_record() -> None:
    project_id = uuid4()
    suggested_update_id = uuid4()
    service = FakeSuggestedUpdateService(
        suggested_update=_suggested_update(
            project_id=project_id, suggested_update_id=suggested_update_id, status="resolved"
        )
    )

    response = suggested_updates_router.update_suggested_update_status(
        suggested_update_id=suggested_update_id,
        body=SuggestedUpdateStatusUpdate(status="resolved", reason="Done"),
        member=_member(project_id),
        suggested_updates=service,
    )

    assert response.status == "resolved"
    assert service.status_args == (project_id, suggested_update_id, "resolved", "Done")


def test_list_suggested_updates_filters_status() -> None:
    project_id = uuid4()
    service = FakeSuggestedUpdateService(
        suggested_updates=[_suggested_update(project_id=project_id)]
    )

    response = suggested_updates_router.list_suggested_updates(
        status_filter="open",
        member=_member(project_id),
        suggested_updates=service,
    )

    assert len(response) == 1
    assert service.list_args == (project_id, "open")


def test_apply_suggested_update_returns_updated_record() -> None:
    project_id = uuid4()
    suggested_update_id = uuid4()
    service = FakeSuggestedUpdateService(
        suggested_update=_suggested_update(
            project_id=project_id,
            suggested_update_id=suggested_update_id,
            status="resolved",
        )
    )

    response = suggested_updates_router.apply_suggested_update(
        suggested_update_id=suggested_update_id,
        member=_member(project_id),
        suggested_updates=service,
    )

    assert response.status == "resolved"
    assert service.apply_args == (project_id, suggested_update_id)


def test_apply_suggested_update_returns_conflict_for_stale_file() -> None:
    service = FakeSuggestedUpdateService(apply_error=FileConflictError("stale"))

    with pytest.raises(HTTPException) as exc:
        suggested_updates_router.apply_suggested_update(
            suggested_update_id=uuid4(),
            member=_member(uuid4()),
            suggested_updates=service,
        )

    assert exc.value.status_code == 409


class FakeSuggestedUpdateService:
    def __init__(
        self,
        *,
        suggested_update: SuggestedUpdateDTO | None = None,
        suggested_updates: list[SuggestedUpdateDTO] | None = None,
        create_error: Exception | None = None,
        status_error: Exception | None = None,
        apply_error: Exception | None = None,
    ) -> None:
        self.suggested_update = suggested_update
        self.suggested_updates = suggested_updates or (
            [] if suggested_update is None else [suggested_update]
        )
        self.create_error = create_error
        self.status_error = status_error
        self.apply_error = apply_error
        self.create_args: dict | None = None
        self.list_args: tuple[UUID, str | None] | None = None
        self.status_args: tuple[UUID, UUID, str, str | None] | None = None
        self.apply_args: tuple[UUID, UUID] | None = None

    def create(self, **kwargs) -> SuggestedUpdateDTO:
        self.create_args = kwargs
        if self.create_error:
            raise self.create_error
        assert self.suggested_update is not None
        return self.suggested_update

    def apply(
        self,
        *,
        project_id: UUID,
        suggested_update_id: UUID,
        actor: Actor,
    ) -> SuggestedUpdateDTO:
        assert actor.via == "web" and actor.user_id is not None
        self.apply_args = (project_id, suggested_update_id)
        if self.apply_error:
            raise self.apply_error
        assert self.suggested_update is not None
        return self.suggested_update

    def list(self, project_id: UUID, *, status: str | None = None):
        self.list_args = (project_id, status)
        return self.suggested_updates

    def set_status(
        self,
        *,
        project_id: UUID,
        suggested_update_id: UUID,
        status: str,
        actor: Actor,
        reason: str | None = None,
    ) -> SuggestedUpdateDTO:
        assert actor.via == "web" and actor.user_id is not None
        self.status_args = (project_id, suggested_update_id, status, reason)
        if self.status_error:
            raise self.status_error
        assert self.suggested_update is not None
        return self.suggested_update


def _member(project_id: UUID) -> MemberContext:
    return MemberContext(
        user=UserDTO(
            id=uuid4(),
            email="member@example.com",
            name="Member",
            is_admin=False,
            created_at=datetime(2026, 5, 16, tzinfo=timezone.utc),
        ),
        project_id=project_id,
        role=Role.member,
    )


def _suggested_update(
    *,
    project_id: UUID,
    file_id: UUID | None = None,
    suggested_update_id: UUID | None = None,
    status: str = "open",
) -> SuggestedUpdateDTO:
    now = datetime(2026, 5, 22, tzinfo=timezone.utc)
    return SuggestedUpdateDTO(
        id=suggested_update_id or uuid4(),
        project_id=project_id,
        target_file_id=file_id or uuid4(),
        target_file_sha256="a" * 64,
        status=status,
        title="Conflict",
        problem="Problem",
        patch=None,
        rationale=None,
        citations=[],
        source_client_id=None,
        source_user_id=None,
        created_at=now,
        updated_at=now,
        status_changed_at=now if status != "open" else None,
    )
