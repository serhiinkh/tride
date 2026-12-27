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

from api.auth.membership import MemberContext, Role, require_project_member
from api.dependencies import get_file_service, get_file_text_service
from api.schemas import (
    AttachmentOut,
    ChunkOut,
    EditableTextOut,
    EditableTextUpdate,
    ExtractedTextOut,
    FileAttributesUpdate,
    FileMetadataUpdate,
    FileOut,
)
from api.services import (
    ChunkNotFoundError,
    DefaultStoreMissingError,
    EditableTextDecodeError,
    EditableTextUnsupportedError,
    FileConflictError,
    FileMetadataUnsupportedError,
    FileNameInvalidError,
    FileNotFoundError,
    FileService,
    FileTextService,
    FileTextUnavailableError,
    FileTooLargeError,
    UnsupportedFileTypeError,
)
from api.services.file_service import (
    FileReplaceUnsupportedError,
    FileRetryUnavailableError,
    FolderNotFoundError,
)
from engine.services import Actor

router = APIRouter(
    prefix="/v1/projects/{project_id}/files",
    tags=["files"],
)


@router.post("", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    member: MemberContext = Depends(require_project_member()),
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
            project_id=member.project_id,
            filename=file.filename or f"upload-{member.project_id}",
            mime_type=file.content_type or "application/octet-stream",
            data=data,
            actor=Actor.web(member.user.id),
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
    folder_id: UUID | None = Query(default=None),
    root_only: bool = Query(default=False),
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> list[FileOut]:
    """List files in the project. By default returns every file (used by the
    chat citation lookup + global search). Pass ``folder_id`` to scope to a
    specific folder, or ``root_only=true`` to return only files at the root."""
    return [
        _file_dto_to_out(d)
        for d in files.list(member.project_id, folder_id=folder_id, root_only=root_only)
    ]


@router.get("/{file_id}", response_model=FileOut)
def get_file(
    file_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    try:
        return _file_dto_to_out(files.get(member.project_id, file_id))
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


@router.patch("/{file_id}", response_model=FileOut)
def update_file_attributes(
    file_id: UUID,
    body: FileAttributesUpdate,
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    try:
        return _file_dto_to_out(
            files.update_attributes(
                project_id=member.project_id, file_id=file_id, attributes=body.attributes
            )
        )
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


@router.post("/{file_id}/retry", response_model=FileOut, status_code=status.HTTP_202_ACCEPTED)
def retry_file_processing(
    file_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    """Retry failed processing without uploading the source file again."""
    try:
        return _file_dto_to_out(files.retry_processing(member.project_id, file_id))
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    except FileConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    except FileRetryUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))


@router.patch("/{file_id}/metadata", response_model=FileOut)
def update_file_metadata(
    file_id: UUID,
    body: FileMetadataUpdate,
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    try:
        return _file_dto_to_out(
            files.update_metadata(
                project_id=member.project_id,
                file_id=file_id,
                actor=Actor.web(member.user.id),
                filename=body.filename,
                folder_id=body.folder_id,
                folder_id_provided="folder_id" in body.model_fields_set,
            )
        )
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "folder not found")
    except FileMetadataUnsupportedError:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "connector-backed files are read-only",
        )
    except FileNameInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))


@router.post("/{file_id}/archive", response_model=FileOut)
def archive_file(
    file_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    try:
        return _file_dto_to_out(
            files.archive(member.project_id, file_id, actor=Actor.web(member.user.id))
        )
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


@router.post("/{file_id}/restore", response_model=FileOut)
def restore_file(
    file_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    try:
        return _file_dto_to_out(
            files.restore(member.project_id, file_id, actor=Actor.web(member.user.id))
        )
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


@router.get("/{file_id}/text", response_model=EditableTextOut)
def get_file_text(
    file_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> EditableTextOut:
    try:
        content, sha256 = files.read_editable_text(member.project_id, file_id)
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    except EditableTextUnsupportedError:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "only direct-uploaded Markdown and text files are editable",
        )
    except EditableTextDecodeError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "file is not valid UTF-8")
    return EditableTextOut(content=content, sha256=sha256)


@router.get("/{file_id}/extracted-text", response_model=ExtractedTextOut)
def get_extracted_text(
    file_id: UUID,
    offset: int = Query(default=0, ge=0),
    member: MemberContext = Depends(require_project_member()),
    texts: FileTextService = Depends(get_file_text_service),
) -> ExtractedTextOut:
    """The text Tride reads from any file, in parts. Notes are not part of it."""
    try:
        part = texts.read(member.project_id, file_id, offset=offset, active_only=False)
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    except FileTextUnavailableError:
        raise HTTPException(status.HTTP_409_CONFLICT, "this file has no text at this position")
    return ExtractedTextOut(content=part.content, next_offset=part.next_offset)


@router.put("/{file_id}/text", response_model=FileOut)
def update_file_text(
    file_id: UUID,
    body: EditableTextUpdate,
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    try:
        return _file_dto_to_out(
            files.update_editable_text(
                project_id=member.project_id,
                file_id=file_id,
                content=body.content,
                expected_sha256=body.expected_sha256,
                actor=Actor.web(member.user.id),
                reason=body.reason,
            )
        )
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    except EditableTextUnsupportedError:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "only direct-uploaded Markdown and text files are editable",
        )
    except FileTooLargeError as e:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(e))
    except FileConflictError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    except DefaultStoreMissingError:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "project default store missing")


@router.put("/{file_id}/content", response_model=FileOut)
async def replace_file(
    file_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    file: UploadFile = File(...),
    reason: str | None = Form(default=None, max_length=2000),
    files: FileService = Depends(get_file_service),
) -> FileOut:
    """Put a new version in place of an uploaded file that Tride cannot edit, such as a
    PDF. Notes on the file are removed."""
    data = await file.read()
    try:
        return _file_dto_to_out(
            files.replace(
                project_id=member.project_id,
                file_id=file_id,
                filename=file.filename or "",
                mime_type=file.content_type or "application/octet-stream",
                data=data,
                actor=Actor.web(member.user.id),
                reason=reason,
            )
        )
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    except FileReplaceUnsupportedError:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "only uploaded files that Tride cannot edit can be replaced",
        )
    except FileNameInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    except FileTooLargeError as e:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(e))
    except FileConflictError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    except DefaultStoreMissingError:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "project default store missing")


@router.get("/{file_id}/download")
def download_file(
    file_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    files: FileService = Depends(get_file_service),
) -> Response:
    """Stream the original uploaded bytes back. Used by the citation panel's
    'Open file' link. The browser handles the download via the
    `Content-Disposition: attachment` header."""
    try:
        data, filename, mime_type = files.read(member.project_id, file_id)
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    # RFC 5987 quoting so filenames with spaces / unicode survive the header.
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    return Response(
        content=data,
        media_type=mime_type,
        headers={"Content-Disposition": disposition},
    )


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(
    file_id: UUID,
    member: MemberContext = Depends(require_project_member(Role.owner)),
    files: FileService = Depends(get_file_service),
):
    try:
        files.delete(member.project_id, file_id, actor=Actor.web(member.user.id))
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


@router.get("/{file_id}/chunks", response_model=list[ChunkOut])
def list_chunks(
    file_id: UUID,
    store_id: UUID | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    around_chunk_id: UUID | None = Query(default=None),
    window: int = Query(default=1, ge=0, le=10),
    member: MemberContext = Depends(require_project_member()),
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
                project_id=member.project_id, chunk_id=around_chunk_id, window=window
            )
            if any(c.file_id != file_id for c in chunks):
                raise ChunkNotFoundError(str(around_chunk_id))
        else:
            chunks = files.list_chunks(
                project_id=member.project_id,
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
            file_id=c.file_id,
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
        folder_display_path=dto.folder_display_path,
        filename=dto.filename,
        mime_type=dto.mime_type,
        byte_size=dto.byte_size,
        sha256=dto.sha256,
        source_type=dto.source_type,
        source_provider=dto.source_provider,
        external_id=dto.external_id,
        created_at=dto.created_at,
        archived_at=dto.archived_at,
        tags=dto.tags,
        document_kind=dto.document_kind,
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
