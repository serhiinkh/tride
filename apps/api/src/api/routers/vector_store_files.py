from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.auth import auth_dependency
from api.dependencies import get_attachment_service
from api.schemas import (
    VectorStoreFileAttributesUpdate,
    VectorStoreFileBatchCreate,
    VectorStoreFileCreate,
    VectorStoreFileOut,
)
from api.services import (
    AttachmentNotFoundError,
    AttachmentService,
    FileNotFoundError,
    VectorStoreNotFoundError,
)
from engine.dto import VectorStoreFileDTO

router = APIRouter(prefix="/v1/vector_stores/{store_id}/files", tags=["vector_store_files"])


@router.post("", response_model=VectorStoreFileOut, status_code=status.HTTP_202_ACCEPTED)
def attach_file(
    store_id: UUID,
    body: VectorStoreFileCreate,
    workspace_id: UUID = Depends(auth_dependency),
    attachments: AttachmentService = Depends(get_attachment_service),
) -> VectorStoreFileOut:
    try:
        dto = attachments.attach(
            workspace_id=workspace_id,
            store_id=store_id,
            file_id=body.file_id,
            attributes=body.attributes,
            chunking_strategy=body.chunking_strategy.model_dump(),
        )
    except VectorStoreNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store not found")
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    return _to_out(dto)


@router.post(
    "/batch", response_model=list[VectorStoreFileOut], status_code=status.HTTP_202_ACCEPTED
)
def attach_files_batch(
    store_id: UUID,
    body: VectorStoreFileBatchCreate,
    workspace_id: UUID = Depends(auth_dependency),
    attachments: AttachmentService = Depends(get_attachment_service),
) -> list[VectorStoreFileOut]:
    items = [
        {
            "file_id": item.file_id,
            "attributes": item.attributes,
            "chunking_strategy": item.chunking_strategy.model_dump(),
        }
        for item in body.items
    ]
    try:
        dtos = attachments.attach_batch(
            workspace_id=workspace_id, store_id=store_id, items=items
        )
    except VectorStoreNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store not found")
    except FileNotFoundError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"file not found: {e}")
    return [_to_out(d) for d in dtos]


@router.get("", response_model=list[VectorStoreFileOut])
def list_attached(
    store_id: UUID,
    status_filter: str | None = Query(None, alias="status"),
    workspace_id: UUID = Depends(auth_dependency),
    attachments: AttachmentService = Depends(get_attachment_service),
) -> list[VectorStoreFileOut]:
    try:
        dtos = attachments.list(
            workspace_id=workspace_id, store_id=store_id, status=status_filter
        )
    except VectorStoreNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store not found")
    return [_to_out(d) for d in dtos]


@router.get("/{vsf_id}", response_model=VectorStoreFileOut)
def get_attached(
    store_id: UUID,
    vsf_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    attachments: AttachmentService = Depends(get_attachment_service),
) -> VectorStoreFileOut:
    try:
        return _to_out(
            attachments.get(workspace_id=workspace_id, store_id=store_id, vsf_id=vsf_id)
        )
    except AttachmentNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store file not found")


@router.patch("/{vsf_id}", response_model=VectorStoreFileOut)
def update_attributes(
    store_id: UUID,
    vsf_id: UUID,
    body: VectorStoreFileAttributesUpdate,
    workspace_id: UUID = Depends(auth_dependency),
    attachments: AttachmentService = Depends(get_attachment_service),
) -> VectorStoreFileOut:
    try:
        dto = attachments.update_attributes(
            workspace_id=workspace_id,
            store_id=store_id,
            vsf_id=vsf_id,
            attributes=body.attributes,
        )
    except AttachmentNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store file not found")
    return _to_out(dto)


@router.delete("/{vsf_id}", status_code=status.HTTP_204_NO_CONTENT)
def detach_file(
    store_id: UUID,
    vsf_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    attachments: AttachmentService = Depends(get_attachment_service),
):
    try:
        attachments.detach(workspace_id=workspace_id, store_id=store_id, vsf_id=vsf_id)
    except AttachmentNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store file not found")


def _to_out(d: VectorStoreFileDTO) -> VectorStoreFileOut:
    return VectorStoreFileOut(
        id=d.id,
        vector_store_id=d.vector_store_id,
        file_id=d.file_id,
        status=d.status,
        attributes=d.attributes,
        chunking_strategy=d.chunking_strategy,
        pending_chunk_count=d.pending_chunk_count,
        error=d.error,
        created_at=d.created_at,
        completed_at=d.completed_at,
    )
