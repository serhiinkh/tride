from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.dto import VectorStoreDTO
from engine.models import VectorStore
from engine.repositories import VectorStoreRepository


class VectorStoreNotFoundError(LookupError):
    """Raised when the requested store doesn't belong to the workspace."""


class VectorStoreService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._stores = VectorStoreRepository(session)

    def create(
        self, *, workspace_id: UUID, name: str, description: str | None = None
    ) -> VectorStoreDTO:
        row = VectorStore(
            workspace_id=workspace_id,
            name=name,
            description=description,
            embedding_dim=get_settings().embedding_dim,
        )
        self._stores.add(row)
        self._session.commit()
        return VectorStoreDTO.model_validate(row)

    def list(self, workspace_id: UUID) -> list[VectorStoreDTO]:
        return [
            VectorStoreDTO.model_validate(r)
            for r in self._stores.list_by_workspace(workspace_id)
        ]

    def get(self, workspace_id: UUID, store_id: UUID) -> VectorStoreDTO:
        row = self._stores.find_by_workspace_and_id(workspace_id, store_id)
        if row is None:
            raise VectorStoreNotFoundError(str(store_id))
        return VectorStoreDTO.model_validate(row)

    def delete(self, workspace_id: UUID, store_id: UUID) -> None:
        row = self._stores.find_by_workspace_and_id(workspace_id, store_id)
        if row is None:
            raise VectorStoreNotFoundError(str(store_id))
        self._stores.delete(row)
        self._session.commit()
