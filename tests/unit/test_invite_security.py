"""Invitations must not let project owners mint account credentials
(security review S-4 stopgap, S-5) and API responses carry baseline security
headers (S-8)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import api.routers.projects.members as members_router
from api import main as api_main
from api.auth.membership import MemberContext, Role
from api.schemas import MemberInvite
from api.services import AccountCreationNotAllowedError, ProjectService
from api.services import project_service as project_service_module
from api.services.auth_service import AuthService
from engine.dto import ProjectMemberDTO, UserDTO


def test_non_admin_cannot_create_account_by_inviting() -> None:
    service = _project_service(existing_user=None)

    with pytest.raises(AccountCreationNotAllowedError):
        service.add_member(project_id=uuid4(), email="new@example.com")

    assert service._members.added == []


def test_admin_can_create_account_by_inviting(monkeypatch: pytest.MonkeyPatch) -> None:
    user_id = uuid4()
    service = _project_service(existing_user=None, created_user_id=user_id)

    class FakeAuthService:
        def __init__(self, _session: object) -> None:
            pass

        def invite(self, *, email: str):
            service._users.by_id[user_id] = _user_row(user_id, email, activated=False)
            return SimpleNamespace(id=user_id), "activation-token"

    monkeypatch.setattr(project_service_module, "AuthService", FakeAuthService)

    _, token = service.add_member(
        project_id=uuid4(), email="new@example.com", can_create_accounts=True
    )

    assert token == "activation-token"
    assert len(service._members.added) == 1


def test_owner_can_still_add_existing_user_without_admin() -> None:
    existing = _user_row(uuid4(), "known@example.com", activated=True)
    service = _project_service(existing_user=existing)

    _, token = service.add_member(project_id=uuid4(), email="known@example.com")

    assert token is None
    assert len(service._members.added) == 1


def test_invite_route_maps_refusal_to_403() -> None:
    class RefusingService:
        def add_member(self, **kwargs):
            assert kwargs["can_create_accounts"] is False
            raise AccountCreationNotAllowedError(kwargs["email"])

    with pytest.raises(HTTPException) as exc:
        members_router.invite_member(
            body=MemberInvite(email="new@example.com"),
            member=_member(is_admin=False),
            svc=RefusingService(),
        )

    assert exc.value.status_code == 403
    assert "admin" in exc.value.detail


def test_non_admin_owner_cannot_resend_invite() -> None:
    with pytest.raises(HTTPException) as exc:
        members_router.resend_invite(
            member_user_id=uuid4(),
            project_member=_member(is_admin=False),
            svc=SimpleNamespace(),
            auth=SimpleNamespace(),
        )

    assert exc.value.status_code == 403


def test_admin_resend_does_not_log_activation_url(caplog: pytest.LogCaptureFixture) -> None:
    pending_id = uuid4()
    project = _member(is_admin=True)
    svc = SimpleNamespace(
        list_members=lambda _project_id: [_member_dto(project.project_id, pending_id)]
    )
    auth = SimpleNamespace(regenerate_activation_token=lambda *, user_id: "secret-token-123")

    with caplog.at_level(logging.INFO):
        out = members_router.resend_invite(
            member_user_id=pending_id, project_member=project, svc=svc, auth=auth
        )

    assert "secret-token-123" in out.activation_url
    assert "secret-token-123" not in caplog.text


def test_auth_service_invite_does_not_log_token(caplog: pytest.LogCaptureFixture) -> None:
    def add(row: object) -> None:
        # Fill the columns the database would default so the DTO validates.
        row.id = uuid4()
        row.created_at = datetime(2026, 12, 21, tzinfo=timezone.utc)
        row.avatar_version = None

    service = AuthService.__new__(AuthService)
    service._session = SimpleNamespace(commit=lambda: None)
    service._users = SimpleNamespace(find_by_email=lambda _email: None, add=add)

    with caplog.at_level(logging.INFO):
        _, token = service.invite(email="new@example.com")

    assert token
    assert "new@example.com" in caplog.text
    assert token not in caplog.text


def test_api_responses_carry_security_headers() -> None:
    with TestClient(api_main.create_app()) as client:
        response = client.get("/healthz")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"


# --- helpers ---


def _member(*, is_admin: bool) -> MemberContext:
    return MemberContext(
        user=UserDTO(
            id=uuid4(),
            email="owner@example.com",
            name="Owner",
            is_admin=is_admin,
            created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        ),
        project_id=uuid4(),
        role=Role.owner,
    )


def _member_dto(project_id: UUID, user_id: UUID) -> ProjectMemberDTO:
    return ProjectMemberDTO(
        project_id=project_id,
        user_id=user_id,
        email="pending@example.com",
        name=None,
        role="member",
        added_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        is_pending=True,
    )


def _user_row(user_id: UUID, email: str, *, activated: bool) -> SimpleNamespace:
    return SimpleNamespace(
        id=user_id,
        email=email,
        name=None,
        avatar_url=None,
        activated_at=datetime(2026, 12, 1, tzinfo=timezone.utc) if activated else None,
    )


class FakeMembers:
    def __init__(self) -> None:
        self.added: list[object] = []

    def add(self, row: object) -> None:
        self.added.append(row)

    def find(self, project_id: UUID, user_id: UUID) -> SimpleNamespace:
        return SimpleNamespace(
            project_id=project_id,
            user_id=user_id,
            role="member",
            added_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        )


def _project_service(
    *, existing_user: SimpleNamespace | None, created_user_id: UUID | None = None
) -> ProjectService:
    service = ProjectService.__new__(ProjectService)
    service._session = SimpleNamespace(commit=lambda: None, rollback=lambda: None)
    service._members = FakeMembers()
    by_id: dict[UUID, SimpleNamespace] = {}
    if existing_user is not None:
        by_id[existing_user.id] = existing_user
    service._users = SimpleNamespace(
        by_id=by_id,
        find_by_email=lambda _email: existing_user,
        find_all_by_email_ci=lambda _email: [existing_user] if existing_user else [],
        find_by_id=lambda user_id: by_id.get(user_id),
    )
    return service
