from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth import auth_dependency
from api.dependencies import get_vector_store_service
from api.schemas import VectorStoreCreate, VectorStoreOut
from api.services import VectorStoreNotFoundError, VectorStoreService
from engine.dto import VectorStoreDTO

router = APIRouter(prefix="/v1/vector_stores", tags=["vector_stores"])


@router.post("", response_model=VectorStoreOut, status_code=status.HTTP_201_CREATED)
def create_store(
    body: VectorStoreCreate,
    workspace_id: UUID = Depends(auth_dependency),
    stores: VectorStoreService = Depends(get_vector_store_service),
) -> VectorStoreOut:
    return _to_out(
        stores.create(workspace_id=workspace_id, name=body.name, description=body.description)
    )


@router.get("", response_model=list[VectorStoreOut])
def list_stores(
    workspace_id: UUID = Depends(auth_dependency),
    stores: VectorStoreService = Depends(get_vector_store_service),
) -> list[VectorStoreOut]:
    return [_to_out(d) for d in stores.list(workspace_id)]


@router.get("/{store_id}", response_model=VectorStoreOut)
def get_store(
    store_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    stores: VectorStoreService = Depends(get_vector_store_service),
) -> VectorStoreOut:
    try:
        return _to_out(stores.get(workspace_id, store_id))
    except VectorStoreNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store not found")


@router.delete("/{store_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_store(
    store_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    stores: VectorStoreService = Depends(get_vector_store_service),
):
    try:
        stores.delete(workspace_id, store_id)
    except VectorStoreNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store not found")


def _to_out(d: VectorStoreDTO) -> VectorStoreOut:
    return VectorStoreOut(
        id=d.id,
        name=d.name,
        description=d.description,
        embedding_dim=d.embedding_dim,
        created_at=d.created_at,
    )
