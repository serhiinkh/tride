"""Project membership: add / list / remove."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth.membership import Role, require_project_member
from api.dependencies import get_project_service
from api.schemas import MemberInvite, MemberOut
from api.services import (
    CannotRemoveLastOwnerError,
    MemberAlreadyExistsError,
    MemberEmailNotFoundError,
    ProjectService,
)
from engine.dto import ProjectMemberDTO

router = APIRouter(
    prefix="/v1/projects/{project_id}/members",
    tags=["members"],
)


@router.post("", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def invite_member(
    project_id: UUID,
    body: MemberInvite,
    _: object = Depends(require_project_member(Role.owner)),
    svc: ProjectService = Depends(get_project_service),
) -> MemberOut:
    try:
        dto = svc.add_member(project_id=project_id, email=body.email, role=body.role)
    except MemberEmailNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no user with that email")
    except MemberAlreadyExistsError:
        raise HTTPException(status.HTTP_409_CONFLICT, "user is already a member")
    return _to_out(dto)


@router.get("", response_model=list[MemberOut])
def list_members(
    project_id: UUID,
    _: object = Depends(require_project_member()),
    svc: ProjectService = Depends(get_project_service),
) -> list[MemberOut]:
    return [_to_out(m) for m in svc.list_members(project_id)]


@router.delete("/{member_user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    project_id: UUID,
    member_user_id: UUID,
    _: object = Depends(require_project_member(Role.owner)),
    svc: ProjectService = Depends(get_project_service),
):
    try:
        svc.remove_member(project_id=project_id, user_id=member_user_id)
    except CannotRemoveLastOwnerError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "cannot remove the last owner of a project"
        )


def _to_out(dto: ProjectMemberDTO) -> MemberOut:
    return MemberOut(
        project_id=dto.project_id,
        user_id=dto.user_id,
        email=dto.email,
        name=dto.name,
        role=dto.role,
        added_at=dto.added_at,
    )
