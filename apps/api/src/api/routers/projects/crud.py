"""Project CRUD: create / list / get / update / delete."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth.cookie import current_user
from api.auth.membership import MemberContext, Role, require_project_member
from api.dependencies import get_project_service
from api.schemas import ProjectCreate, ProjectOut, ProjectUpdate
from api.services import ProjectNotFoundError, ProjectService
from engine.dto import ProjectDTO, UserDTO

router = APIRouter(prefix="/v1/projects", tags=["projects"])


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    body: ProjectCreate,
    user: UserDTO = Depends(current_user),
    svc: ProjectService = Depends(get_project_service),
) -> ProjectOut:
    dto = svc.create(owner_user_id=user.id, name=body.name, description=body.description)
    return _to_out(dto)


@router.get("", response_model=list[ProjectOut])
def list_projects(
    user: UserDTO = Depends(current_user),
    svc: ProjectService = Depends(get_project_service),
) -> list[ProjectOut]:
    return [_to_out(p) for p in svc.list_for_user(user.id)]


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    svc: ProjectService = Depends(get_project_service),
) -> ProjectOut:
    try:
        return _to_out(svc.get(project_id, requester_role=member.role.value))
    except ProjectNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: UUID,
    body: ProjectUpdate,
    member: MemberContext = Depends(require_project_member(Role.owner)),
    svc: ProjectService = Depends(get_project_service),
) -> ProjectOut:
    try:
        return _to_out(
            svc.update(
                project_id=project_id,
                name=body.name,
                description=body.description,
                requester_role=member.role.value,
            )
        )
    except ProjectNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: UUID,
    _: MemberContext = Depends(require_project_member(Role.owner)),
    svc: ProjectService = Depends(get_project_service),
):
    try:
        svc.delete(project_id)
    except ProjectNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")


def _to_out(dto: ProjectDTO) -> ProjectOut:
    return ProjectOut(
        id=dto.id,
        name=dto.name,
        description=dto.description,
        created_by_user_id=dto.created_by_user_id,
        created_at=dto.created_at,
        your_role=dto.your_role,
    )
