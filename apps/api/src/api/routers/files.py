from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status

from api.auth import auth_dependency
from api.dependencies import get_file_service
from api.schemas import ChunkOut, FileOut
from api.services import (
    FileAttachedError,
    FileNotFoundError,
    FileService,
    FileTooLargeError,
)
from engine.dto import ChunkPreviewDTO, FileDTO

router = APIRouter(prefix="/v1/files", tags=["files"])


@router.post("", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    workspace_id: UUID = Depends(auth_dependency),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    data = await file.read()
    try:
        dto = files.upload(
            workspace_id=workspace_id,
            filename=file.filename or f"upload-{workspace_id}",
            mime_type=file.content_type or "application/octet-stream",
            data=data,
        )
    except FileTooLargeError as e:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(e))
    return _to_file_out(dto)


@router.get("", response_model=list[FileOut])
def list_files(
    workspace_id: UUID = Depends(auth_dependency),
    files: FileService = Depends(get_file_service),
) -> list[FileOut]:
    return [_to_file_out(d) for d in files.list(workspace_id)]


@router.get("/{file_id}", response_model=FileOut)
def get_file(
    file_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    try:
        return _to_file_out(files.get(workspace_id, file_id))
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(
    file_id: UUID,
    force: bool = Query(False),
    workspace_id: UUID = Depends(auth_dependency),
    files: FileService = Depends(get_file_service),
):
    try:
        files.delete(workspace_id, file_id, force=force)
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    except FileAttachedError as e:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"attached_to": [str(v) for v in e.attached_store_ids]},
        )


@router.get("/{file_id}/chunks", response_model=list[ChunkOut])
def list_chunks(
    file_id: UUID,
    vector_store_id: UUID | None = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    workspace_id: UUID = Depends(auth_dependency),
    files: FileService = Depends(get_file_service),
) -> list[ChunkOut]:
    """Preview parsed content. Scoped to one (file, store) pair so the same
    file attached with different chunking strategies in different stores is
    inspectable independently."""
    try:
        dtos = files.list_chunks(
            workspace_id=workspace_id,
            file_id=file_id,
            vector_store_id=vector_store_id,
            limit=limit,
            offset=offset,
        )
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    return [_to_chunk_out(d, file_id) for d in dtos]


def _to_file_out(d: FileDTO) -> FileOut:
    return FileOut(
        id=d.id,
        filename=d.filename,
        mime_type=d.mime_type,
        byte_size=d.byte_size,
        sha256=d.sha256,
        created_at=d.created_at,
    )


def _to_chunk_out(d: ChunkPreviewDTO, file_id: UUID) -> ChunkOut:
    return ChunkOut(
        id=d.id,
        vector_store_file_id=d.vector_store_file_id,
        vector_store_id=d.vector_store_id,
        file_id=file_id,
        ordinal=d.ordinal,
        page_no=d.page_no,
        content=d.content,
    )
