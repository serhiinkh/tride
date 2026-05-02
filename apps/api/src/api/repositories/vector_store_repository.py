from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import VectorStore


class VectorStoreRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_workspace_and_id(
        self, workspace_id: UUID, store_id: UUID
    ) -> VectorStore | None:
        return self._s.execute(
            select(VectorStore).where(
                VectorStore.id == store_id, VectorStore.workspace_id == workspace_id
            )
        ).scalar_one_or_none()

    def list_by_workspace(self, workspace_id: UUID) -> list[VectorStore]:
        return list(
            self._s.execute(
                select(VectorStore)
                .where(VectorStore.workspace_id == workspace_id)
                .order_by(VectorStore.created_at.desc())
            ).scalars()
        )

    def find_existing_ids(
        self, workspace_id: UUID, ids: Iterable[UUID]
    ) -> set[UUID]:
        """Used by search to validate every vector_store_id belongs to the workspace."""
        rows = self._s.execute(
            select(VectorStore.id).where(
                VectorStore.workspace_id == workspace_id, VectorStore.id.in_(list(ids))
            )
        ).scalars()
        return set(rows)

    def add(self, store: VectorStore) -> None:
        self._s.add(store)

    def delete(self, store: VectorStore) -> None:
        self._s.delete(store)
