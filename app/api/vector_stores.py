from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import auth_dependency
from app.config import get_settings
from app.db import get_session
from app.models import VectorStore
from app.schemas import VectorStoreCreate, VectorStoreOut

router = APIRouter(prefix="/v1/vector_stores", tags=["vector_stores"])


@router.post("", response_model=VectorStoreOut, status_code=status.HTTP_201_CREATED)
def create_store(
    body: VectorStoreCreate,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> VectorStoreOut:
    row = VectorStore(
        workspace_id=workspace_id,
        name=body.name,
        description=body.description,
        embedding_dim=get_settings().embedding_dim,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return _to_out(row)


@router.get("", response_model=list[VectorStoreOut])
def list_stores(
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> list[VectorStoreOut]:
    rows = session.execute(
        select(VectorStore)
        .where(VectorStore.workspace_id == workspace_id)
        .order_by(VectorStore.created_at.desc())
    ).scalars().all()
    return [_to_out(r) for r in rows]


@router.get("/{store_id}", response_model=VectorStoreOut)
def get_store(
    store_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
) -> VectorStoreOut:
    row = _require_store(session, workspace_id, store_id)
    return _to_out(row)


@router.delete("/{store_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_store(
    store_id: UUID,
    workspace_id: UUID = Depends(auth_dependency),
    session: Session = Depends(get_session),
):
    row = _require_store(session, workspace_id, store_id)
    session.delete(row)
    session.commit()


def _require_store(session: Session, workspace_id: UUID, store_id: UUID) -> VectorStore:
    row = session.execute(
        select(VectorStore).where(
            VectorStore.id == store_id, VectorStore.workspace_id == workspace_id
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "vector store not found")
    return row


def _to_out(row: VectorStore) -> VectorStoreOut:
    return VectorStoreOut(
        id=row.id,
        name=row.name,
        description=row.description,
        embedding_dim=row.embedding_dim,
        created_at=row.created_at,
    )
