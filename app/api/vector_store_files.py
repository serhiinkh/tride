from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import auth_dependency
from app.db import get_session
from app.models import File, VectorStore, VectorStoreFile
from app.queues import get_queue
from app.schemas import (
    VectorStoreFileAttributesUpdate,
    VectorStoreFileBatchCreate,
    VectorStoreFileCreate,
    VectorStoreFileOut,
)

router = APIRouter(prefix="/v1/vector_stores/{store_id}/files", tags=["vector_store_files"])


@router.post("", response_model=VectorStoreFileOut, status_code=status.HTTP_202_ACCEPTED)
def attach_file(
    store_id: UUID,
    body: VectorStoreFileCreate,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> VectorStoreFileOut:
    _require_store(session, workspace_id, store_id)
    _require_file(session, workspace_id, body.file_id)

    vsf = VectorStoreFile(
        workspace_id=workspace_id,
        vector_store_id=store_id,
        file_id=body.file_id,
        attributes=body.attributes,
        chunking_strategy=body.chunking_strategy.model_dump(),
        status="in_progress",
    )
    session.add(vsf)
    session.commit()
    session.refresh(vsf)

    get_queue().enqueue("ingest_job", {"vsf_id": str(vsf.id)})
    return _to_out(vsf)


@router.post("/batch", response_model=list[VectorStoreFileOut], status_code=status.HTTP_202_ACCEPTED)
def attach_files_batch(
    store_id: UUID,
    body: VectorStoreFileBatchCreate,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> list[VectorStoreFileOut]:
    _require_store(session, workspace_id, store_id)

    out: list[VectorStoreFileOut] = []
    queue = get_queue()
    for item in body.items:
        _require_file(session, workspace_id, item.file_id)
        vsf = VectorStoreFile(
            workspace_id=workspace_id,
            vector_store_id=store_id,
            file_id=item.file_id,
            attributes=item.attributes,
            chunking_strategy=item.chunking_strategy.model_dump(),
            status="in_progress",
        )
        session.add(vsf)
        session.flush()
        out.append(_to_out(vsf))
    session.commit()

    for vsf_out in out:
        queue.enqueue("ingest_job", {"vsf_id": str(vsf_out.id)})
    return out


@router.get("", response_model=list[VectorStoreFileOut])
def list_attached(
    store_id: UUID,
    status_filter: str | None = Query(None, alias="status"),
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> list[VectorStoreFileOut]:
    _require_store(session, workspace_id, store_id)
    q = (
        select(VectorStoreFile)
        .where(
            VectorStoreFile.workspace_id == workspace_id,
            VectorStoreFile.vector_store_id == store_id,
        )
        .order_by(VectorStoreFile.created_at.desc())
    )
    if status_filter:
        q = q.where(VectorStoreFile.status == status_filter)
    rows = session.execute(q).scalars().all()
    return [_to_out(r) for r in rows]


@router.get("/{vsf_id}", response_model=VectorStoreFileOut)
def get_attached(
    store_id: UUID,
    vsf_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> VectorStoreFileOut:
    return _to_out(_require_vsf(session, workspace_id, store_id, vsf_id))


@router.patch("/{vsf_id}", response_model=VectorStoreFileOut)
def update_attributes(
    store_id: UUID,
    vsf_id: UUID,
    body: VectorStoreFileAttributesUpdate,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> VectorStoreFileOut:
    vsf = _require_vsf(session, workspace_id, store_id, vsf_id)
    vsf.attributes = body.attributes
    session.commit()
    session.refresh(vsf)
    return _to_out(vsf)


@router.delete("/{vsf_id}", status_code=status.HTTP_204_NO_CONTENT)
def detach_file(
    store_id: UUID,
    vsf_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
):
    vsf = _require_vsf(session, workspace_id, store_id, vsf_id)
    session.delete(vsf)
    session.commit()


def _require_store(session: Session, workspace_id: UUID, store_id: UUID) -> None:
    row = session.execute(
        select(VectorStore).where(
            VectorStore.id == store_id, VectorStore.workspace_id == workspace_id
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store not found")


def _require_file(session: Session, workspace_id: UUID, file_id: UUID) -> None:
    row = session.execute(
        select(File).where(File.id == file_id, File.workspace_id == workspace_id)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")


def _require_vsf(
    session: Session, workspace_id: UUID, store_id: UUID, vsf_id: UUID
) -> VectorStoreFile:
    row = session.execute(
        select(VectorStoreFile).where(
            VectorStoreFile.id == vsf_id,
            VectorStoreFile.workspace_id == workspace_id,
            VectorStoreFile.vector_store_id == store_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store file not found")
    return row


def _to_out(row: VectorStoreFile) -> VectorStoreFileOut:
    return VectorStoreFileOut(
        id=row.id,
        vector_store_id=row.vector_store_id,
        file_id=row.file_id,
        status=row.status,
        attributes=row.attributes,
        chunking_strategy=row.chunking_strategy,
        pending_chunk_count=row.pending_chunk_count,
        error=row.error,
        created_at=row.created_at,
        completed_at=row.completed_at,
    )
