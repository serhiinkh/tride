"""Project membership: add / list / remove."""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth.membership import MemberContext, Role, require_project_member
from api.auth.oidc import password_sign_in_enabled
from api.dependencies import get_auth_service, get_project_service
from api.schemas import MemberInvite, MemberOut, ResendInviteOut
from api.services import (
    AccountCreationNotAllowedError,
    CannotRemoveLastOwnerError,
    MemberAlreadyExistsError,
    ProjectService,
)
from api.services.auth_service import AuthService, UserNotFoundError
from engine.config import get_settings
from engine.dto import ProjectMemberDTO

router = APIRouter(
    prefix="/v1/projects/{project_id}/members",
    tags=["members"],
)

log = logging.getLogger(__name__)


@router.post("", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def invite_member(
    body: MemberInvite,
    member: MemberContext = Depends(require_project_member(Role.owner)),
    svc: ProjectService = Depends(get_project_service),
) -> MemberOut:
    try:
        dto, activation_token = svc.add_member(
            project_id=member.project_id,
            email=body.email,
            can_create_accounts=member.user.is_admin,
            sign_in_invites=not password_sign_in_enabled(),
        )
    except MemberAlreadyExistsError:
        raise HTTPException(status.HTTP_409_CONFLICT, "user is already a member")
    except AccountCreationNotAllowedError:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This person doesn't have a Tride account yet. Ask an admin to invite them.",
        )

    activation_url: str | None = None
    if activation_token is not None:
        activation_url = f"{get_settings().web_base_url}/register?token={activation_token}"
        # Never log activation URLs: they are bearer secrets for the account.
        log.info("invitation: project=%s email=%s", member.project_id, body.email)
    return _to_out(dto, activation_url=activation_url)


@router.get("", response_model=list[MemberOut])
def list_members(
    member: MemberContext = Depends(require_project_member()),
    svc: ProjectService = Depends(get_project_service),
) -> list[MemberOut]:
    return [_to_out(m) for m in svc.list_members(member.project_id)]


@router.post("/{member_user_id}/resend-invite", response_model=ResendInviteOut)
def resend_invite(
    member_user_id: UUID,
    project_member: MemberContext = Depends(require_project_member(Role.owner)),
    svc: ProjectService = Depends(get_project_service),
    auth: AuthService = Depends(get_auth_service),
) -> ResendInviteOut:
    """Issue a fresh activation token for a still-pending member and return
    the new URL. Use case: admin closed the original invite toast and needs
    the link again.

    Admin only: the URL lets whoever holds it set the account's password, so
    project owners must not be able to mint one for an arbitrary pending user."""
    if not password_sign_in_enabled():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Invitation links are off. The invited person joins by signing in with their email.",
        )
    if not project_member.user.is_admin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only an admin can create a new invitation link."
        )
    members = svc.list_members(project_member.project_id)
    member = next((m for m in members if m.user_id == member_user_id), None)
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such member")
    if not member.is_pending:
        raise HTTPException(status.HTTP_409_CONFLICT, "member is already activated")

    try:
        token = auth.regenerate_activation_token(user_id=member_user_id)
    except UserNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such user")

    activation_url = f"{get_settings().web_base_url}/register?token={token}"
    log.info("invitation resent: project=%s email=%s", project_member.project_id, member.email)
    return ResendInviteOut(activation_url=activation_url)


@router.delete("/{member_user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    member_user_id: UUID,
    member: MemberContext = Depends(require_project_member(Role.owner)),
    svc: ProjectService = Depends(get_project_service),
):
    try:
        svc.remove_member(project_id=member.project_id, user_id=member_user_id)
    except CannotRemoveLastOwnerError:
        raise HTTPException(status.HTTP_409_CONFLICT, "cannot remove the last owner of a project")


def _to_out(dto: ProjectMemberDTO, *, activation_url: str | None = None) -> MemberOut:
    return MemberOut(
        avatar_url=dto.avatar_url,
        project_id=dto.project_id,
        user_id=dto.user_id,
        email=dto.email,
        name=dto.name,
        role=dto.role,
        added_at=dto.added_at,
        is_pending=dto.is_pending,
        activation_url=activation_url,
    )
