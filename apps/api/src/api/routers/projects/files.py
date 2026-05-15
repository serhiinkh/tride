"""File upload + lifecycle, scoped to a project.

Upload combines persistence + attachment + ingestion enqueue. The default
store is used when `store_id` is not supplied as a query param.
"""

from __future__ import annotations

import json
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from urllib.parse import quote

from api.auth.membership import require_project_member
from api.auth.project_token import ProjectAccessContext, require_project_read_access
from api.dependencies import get_file_service
from api.schemas import (
    AttachmentOut,
    ChunkOut,
    FileAttributesUpdate,
    FileOut,
)
from api.services import (
    ChunkNotFoundError,
    DefaultStoreMissingError,
    FileNotFoundError,
    FileService,
    FileTooLargeError,
    UnsupportedFileTypeError,
)
from api.services.file_service import FolderNotFoundError

router = APIRouter(
    prefix="/v1/projects/{project_id}/files",
    tags=["files"],
)


@router.post("", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    project_id: UUID,
    _: object = Depends(require_project_member()),
    file: UploadFile = File(...),
    chunking_strategy: str | None = Form(default=None),
    attributes: str | None = Form(default=None),
    folder_id: UUID | None = Form(default=None),
    store_id: UUID | None = Query(default=None),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    data = await file.read()
    try:
        dto = files.upload(
            project_id=project_id,
            filename=file.filename or f"upload-{project_id}",
            mime_type=file.content_type or "application/octet-stream",
            data=data,
            attributes=_parse_json(attributes),
            chunking_strategy=_parse_json(chunking_strategy),
            store_id=store_id,
            folder_id=folder_id,
        )
    except FileTooLargeError as e:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(e))
    except UnsupportedFileTypeError as e:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(e))
    except DefaultStoreMissingError:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "project default store missing")
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "folder not found")
    return _file_dto_to_out(dto)


@router.get("", response_model=list[FileOut])
def list_files(
    project_id: UUID,
    folder_id: UUID | None = Query(default=None),
    root_only: bool = Query(default=False),
    _: ProjectAccessContext = Depends(require_project_read_access("files:read")),
    files: FileService = Depends(get_file_service),
) -> list[FileOut]:
    """List files in the project. By default returns every file (used by the
    chat citation lookup + global search). Pass ``folder_id`` to scope to a
    specific folder, or ``root_only=true`` to return only files at the root."""
    return [
        _file_dto_to_out(d)
        for d in files.list(project_id, folder_id=folder_id, root_only=root_only)
    ]


@router.get("/{file_id}", response_model=FileOut)
def get_file(
    project_id: UUID,
    file_id: UUID,
    _: ProjectAccessContext = Depends(require_project_read_access("files:read")),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    try:
        return _file_dto_to_out(files.get(project_id, file_id))
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


@router.patch("/{file_id}", response_model=FileOut)
def update_file_attributes(
    project_id: UUID,
    file_id: UUID,
    body: FileAttributesUpdate,
    _: object = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    try:
        return _file_dto_to_out(
            files.update_attributes(
                project_id=project_id, file_id=file_id, attributes=body.attributes
            )
        )
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


@router.get("/{file_id}/download")
def download_file(
    project_id: UUID,
    file_id: UUID,
    _: object = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> Response:
    """Stream the original uploaded bytes back. Used by the citation panel's
    'Open file' link. The browser handles the download via the
    `Content-Disposition: attachment` header."""
    try:
        data, filename, mime_type = files.read(project_id, file_id)
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    # RFC 5987 quoting so filenames with spaces / unicode survive the header.
    disposition = f'attachment; filename*=UTF-8\'\'{quote(filename)}'
    return Response(
        content=data,
        media_type=mime_type,
        headers={"Content-Disposition": disposition},
    )


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(
    project_id: UUID,
    file_id: UUID,
    _: object = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
):
    try:
        files.delete(project_id, file_id)
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


@router.get("/{file_id}/chunks", response_model=list[ChunkOut])
def list_chunks(
    project_id: UUID,
    file_id: UUID,
    store_id: UUID | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    around_chunk_id: UUID | None = Query(default=None),
    window: int = Query(default=1, ge=0, le=10),
    _: ProjectAccessContext = Depends(require_project_read_access("files:read")),
    files: FileService = Depends(get_file_service),
) -> list[ChunkOut]:
    """List chunks for a file. Two modes:

    - **Default**: paginated, ordered by `(store_id, ordinal)`. Use `limit` / `offset`.
    - **Citation context**: pass `around_chunk_id` to get the cited chunk plus
      `±window` neighbours from the same StoreFile. `limit` / `offset` are
      ignored in this mode.
    """
    try:
        if around_chunk_id is not None:
            chunks = files.get_chunk_context(
                project_id=project_id, chunk_id=around_chunk_id, window=window
            )
        else:
            chunks = files.list_chunks(
                project_id=project_id,
                file_id=file_id,
                store_id=store_id,
                limit=limit,
                offset=offset,
            )
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    except ChunkNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chunk not found")
    return [
        ChunkOut(
            id=c.id,
            store_file_id=c.store_file_id,
            store_id=c.store_id,
            file_id=file_id,
            ordinal=c.ordinal,
            page_no=c.page_no,
            content=c.content,
        )
        for c in chunks
    ]


def _parse_json(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"invalid JSON: {e}")
    if not isinstance(parsed, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "expected JSON object")
    return parsed


def _file_dto_to_out(dto) -> FileOut:
    return FileOut(
        id=dto.id,
        project_id=dto.project_id,
        folder_id=dto.folder_id,
        folder_path=dto.folder_path,
        filename=dto.filename,
        mime_type=dto.mime_type,
        byte_size=dto.byte_size,
        sha256=dto.sha256,
        created_at=dto.created_at,
        attachments=[
            AttachmentOut(
                id=a.id,
                store_id=a.store_id,
                status=a.status,
                attributes=a.attributes,
                chunking_strategy=a.chunking_strategy,
                pending_chunk_count=a.pending_chunk_count,
                error=a.error,
                summary=a.summary,
                label=a.label,
                summary_error=a.summary_error,
                created_at=a.created_at,
                completed_at=a.completed_at,
            )
            for a in dto.attachments
        ],
    )
