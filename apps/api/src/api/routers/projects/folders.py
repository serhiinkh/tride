"""Folder CRUD: create / list / get / rename / delete."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth.membership import MemberContext, Role, require_project_member
from api.dependencies import get_folder_service
from api.schemas import FolderCreate, FolderOut, FolderRename
from api.services import (
    FolderNameInvalidError,
    FolderNotFoundError,
    FolderService,
)
from engine.dto import FolderDTO
from engine.services import Actor

router = APIRouter(
    prefix="/v1/projects/{project_id}/folders",
    tags=["folders"],
)


@router.get("", response_model=list[FolderOut])
def list_folders(
    ctx: MemberContext = Depends(require_project_member()),
    svc: FolderService = Depends(get_folder_service),
) -> list[FolderOut]:
    return [_to_out(f) for f in svc.list(project_id=ctx.project_id)]


@router.post("", response_model=FolderOut, status_code=status.HTTP_201_CREATED)
def create_folder(
    body: FolderCreate,
    ctx: MemberContext = Depends(require_project_member()),
    svc: FolderService = Depends(get_folder_service),
) -> FolderOut:
    try:
        dto = svc.create(
            project_id=ctx.project_id,
            parent_folder_id=body.parent_folder_id,
            name=body.name,
        )
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "parent folder not found")
    except FolderNameInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _to_out(dto)


@router.patch("/{folder_id}", response_model=FolderOut)
def rename_folder(
    folder_id: UUID,
    body: FolderRename,
    ctx: MemberContext = Depends(require_project_member()),
    svc: FolderService = Depends(get_folder_service),
) -> FolderOut:
    try:
        dto = svc.rename(project_id=ctx.project_id, folder_id=folder_id, new_name=body.name)
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "folder not found")
    except FolderNameInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _to_out(dto)


@router.post("/{folder_id}/archive", response_model=FolderOut)
def archive_folder(
    folder_id: UUID,
    ctx: MemberContext = Depends(require_project_member()),
    svc: FolderService = Depends(get_folder_service),
) -> FolderOut:
    try:
        dto = svc.archive(
            project_id=ctx.project_id, folder_id=folder_id, actor=Actor.web(ctx.user.id)
        )
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "folder not found")
    return _to_out(dto)


@router.post("/{folder_id}/restore", response_model=FolderOut)
def restore_folder(
    folder_id: UUID,
    ctx: MemberContext = Depends(require_project_member()),
    svc: FolderService = Depends(get_folder_service),
) -> FolderOut:
    try:
        dto = svc.restore(
            project_id=ctx.project_id, folder_id=folder_id, actor=Actor.web(ctx.user.id)
        )
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "folder not found")
    return _to_out(dto)


@router.delete("/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_folder(
    folder_id: UUID,
    ctx: MemberContext = Depends(require_project_member(Role.owner)),
    svc: FolderService = Depends(get_folder_service),
):
    try:
        svc.delete(project_id=ctx.project_id, folder_id=folder_id, actor=Actor.web(ctx.user.id))
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "folder not found")


def _to_out(dto: FolderDTO) -> FolderOut:
    return FolderOut(
        id=dto.id,
        project_id=dto.project_id,
        parent_folder_id=dto.parent_folder_id,
        name=dto.name,
        path=dto.path,
        display_path=dto.display_path,
        created_at=dto.created_at,
        updated_at=dto.updated_at,
        archived_at=dto.archived_at,
    )
