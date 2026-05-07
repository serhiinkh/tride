"""Folder CRUD: create / list / get / rename / delete."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth.membership import require_project_member
from api.dependencies import get_folder_service
from api.schemas import FolderCreate, FolderOut, FolderRename
from api.services import (
    FolderNameConflictError,
    FolderNameInvalidError,
    FolderNotFoundError,
    FolderService,
)
from engine.dto import FolderDTO

router = APIRouter(
    prefix="/v1/projects/{project_id}/folders",
    tags=["folders"],
    dependencies=[Depends(require_project_member())],
)


@router.get("", response_model=list[FolderOut])
def list_folders(
    project_id: UUID,
    svc: FolderService = Depends(get_folder_service),
) -> list[FolderOut]:
    return [_to_out(f) for f in svc.list(project_id=project_id)]


@router.post("", response_model=FolderOut, status_code=status.HTTP_201_CREATED)
def create_folder(
    project_id: UUID,
    body: FolderCreate,
    svc: FolderService = Depends(get_folder_service),
) -> FolderOut:
    try:
        dto = svc.create(
            project_id=project_id,
            parent_folder_id=body.parent_folder_id,
            name=body.name,
        )
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "parent folder not found")
    except FolderNameConflictError:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "a folder with that name already exists here",
        )
    except FolderNameInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _to_out(dto)


@router.patch("/{folder_id}", response_model=FolderOut)
def rename_folder(
    project_id: UUID,
    folder_id: UUID,
    body: FolderRename,
    svc: FolderService = Depends(get_folder_service),
) -> FolderOut:
    try:
        dto = svc.rename(
            project_id=project_id, folder_id=folder_id, new_name=body.name
        )
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "folder not found")
    except FolderNameConflictError:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "a folder with that name already exists here",
        )
    except FolderNameInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _to_out(dto)


@router.delete("/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_folder(
    project_id: UUID,
    folder_id: UUID,
    svc: FolderService = Depends(get_folder_service),
):
    try:
        svc.delete(project_id=project_id, folder_id=folder_id)
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "folder not found")


def _to_out(dto: FolderDTO) -> FolderOut:
    return FolderOut(
        id=dto.id,
        project_id=dto.project_id,
        parent_folder_id=dto.parent_folder_id,
        name=dto.name,
        path=dto.path,
        created_at=dto.created_at,
        updated_at=dto.updated_at,
    )
