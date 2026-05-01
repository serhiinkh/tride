import hashlib
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import auth_dependency
from app.config import get_settings
from app.db import get_session
from app.models import Chunk
from app.models import File as FileRow
from app.models import VectorStoreFile
from app.schemas import ChunkOut, FileOut
from app.storage import get_file_storage

router = APIRouter(prefix="/v1/files", tags=["files"])


@router.post("", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> FileOut:
    settings = get_settings()
    data = await file.read()
    if len(data) > settings.max_file_bytes:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"file exceeds max size of {settings.max_file_bytes} bytes",
        )

    sha = hashlib.sha256(data).hexdigest()
    existing = session.execute(
        select(FileRow).where(FileRow.workspace_id == workspace_id, FileRow.sha256 == sha)
    ).scalar_one_or_none()
    if existing is not None:
        return _to_out(existing)

    file_id = uuid4()
    storage_key = f"{workspace_id}/{file_id}"
    get_file_storage().put(storage_key, data, file.content_type or "application/octet-stream")

    row = FileRow(
        id=file_id,
        workspace_id=workspace_id,
        filename=file.filename or storage_key,
        mime_type=file.content_type or "application/octet-stream",
        byte_size=len(data),
        sha256=sha,
        storage_key=storage_key,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return _to_out(row)


@router.get("", response_model=list[FileOut])
def list_files(
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> list[FileOut]:
    rows = session.execute(
        select(FileRow).where(FileRow.workspace_id == workspace_id).order_by(FileRow.created_at.desc())
    ).scalars().all()
    return [_to_out(r) for r in rows]


@router.get("/{file_id}", response_model=FileOut)
def get_file(
    file_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> FileOut:
    row = _require_file(session, workspace_id, file_id)
    return _to_out(row)


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(
    file_id: UUID,
    force: bool = Query(False),
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
):
    row = _require_file(session, workspace_id, file_id)
    attached = session.execute(
        select(VectorStoreFile.vector_store_id).where(
            VectorStoreFile.workspace_id == workspace_id,
            VectorStoreFile.file_id == file_id,
        )
    ).scalars().all()
    if attached and not force:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"attached_to": [str(v) for v in attached]},
        )
    if attached:
        session.execute(
            VectorStoreFile.__table__.delete().where(
                VectorStoreFile.workspace_id == workspace_id,
                VectorStoreFile.file_id == file_id,
            )
        )
    get_file_storage().delete(row.storage_key)
    session.delete(row)
    session.commit()


@router.get("/{file_id}/chunks", response_model=list[ChunkOut])
def list_chunks(
    file_id: UUID,
    vector_store_id: UUID | None = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> list[ChunkOut]:
    """Preview parsed content. Scoped to one (file, store) pair so the same
    file attached with different chunking strategies in different stores is
    inspectable independently."""
    _require_file(session, workspace_id, file_id)
    stmt = (
        select(Chunk)
        .join(VectorStoreFile, VectorStoreFile.id == Chunk.vector_store_file_id)
        .where(
            Chunk.workspace_id == workspace_id,
            VectorStoreFile.file_id == file_id,
        )
        .order_by(Chunk.vector_store_id, Chunk.ordinal)
        .limit(limit)
        .offset(offset)
    )
    if vector_store_id is not None:
        stmt = stmt.where(Chunk.vector_store_id == vector_store_id)
    rows = session.execute(stmt).scalars().all()
    return [
        ChunkOut(
            id=r.id,
            vector_store_file_id=r.vector_store_file_id,
            vector_store_id=r.vector_store_id,
            file_id=file_id,
            ordinal=r.ordinal,
            page_no=r.page_no,
            content=r.content,
        )
        for r in rows
    ]


def _require_file(session: Session, workspace_id: UUID, file_id: UUID) -> FileRow:
    row = session.execute(
        select(FileRow).where(FileRow.id == file_id, FileRow.workspace_id == workspace_id)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    return row


def _to_out(row: FileRow) -> FileOut:
    return FileOut(
        id=row.id,
        filename=row.filename,
        mime_type=row.mime_type,
        byte_size=row.byte_size,
        sha256=row.sha256,
        created_at=row.created_at,
    )
