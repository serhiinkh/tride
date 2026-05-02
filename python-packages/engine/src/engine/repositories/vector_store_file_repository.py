from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from engine.models import VectorStoreFile


class VectorStoreFileRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_id_in_store(
        self, workspace_id: UUID, store_id: UUID, vsf_id: UUID
    ) -> VectorStoreFile | None:
        return self._s.execute(
            select(VectorStoreFile).where(
                VectorStoreFile.id == vsf_id,
                VectorStoreFile.workspace_id == workspace_id,
                VectorStoreFile.vector_store_id == store_id,
            )
        ).scalar_one_or_none()

    def lock_by_id(self, vsf_id: UUID) -> VectorStoreFile | None:
        """SELECT ... FOR UPDATE — used by ingestion to serialize processing."""
        return self._s.execute(
            select(VectorStoreFile)
            .where(VectorStoreFile.id == vsf_id)
            .with_for_update()
        ).scalar_one_or_none()

    def list_by_store(
        self,
        workspace_id: UUID,
        store_id: UUID,
        status: str | None = None,
    ) -> list[VectorStoreFile]:
        stmt = (
            select(VectorStoreFile)
            .where(
                VectorStoreFile.workspace_id == workspace_id,
                VectorStoreFile.vector_store_id == store_id,
            )
            .order_by(VectorStoreFile.created_at.desc())
        )
        if status is not None:
            stmt = stmt.where(VectorStoreFile.status == status)
        return list(self._s.execute(stmt).scalars())

    def list_attached_store_ids_for_file(
        self, workspace_id: UUID, file_id: UUID
    ) -> list[UUID]:
        return list(
            self._s.execute(
                select(VectorStoreFile.vector_store_id).where(
                    VectorStoreFile.workspace_id == workspace_id,
                    VectorStoreFile.file_id == file_id,
                )
            ).scalars()
        )

    def add(self, vsf: VectorStoreFile) -> None:
        self._s.add(vsf)

    def delete(self, vsf: VectorStoreFile) -> None:
        self._s.delete(vsf)

    def delete_all_for_file(self, workspace_id: UUID, file_id: UUID) -> None:
        self._s.execute(
            delete(VectorStoreFile).where(
                VectorStoreFile.workspace_id == workspace_id,
                VectorStoreFile.file_id == file_id,
            )
        )

    def set_attributes(self, vsf_id: UUID, attributes: dict) -> None:
        self._s.execute(
            update(VectorStoreFile)
            .where(VectorStoreFile.id == vsf_id)
            .values(attributes=attributes)
        )

    def set_pending_chunk_count(self, vsf_id: UUID, count: int) -> None:
        self._s.execute(
            update(VectorStoreFile)
            .where(VectorStoreFile.id == vsf_id)
            .values(pending_chunk_count=count)
        )

    def decrement_pending(self, vsf_id: UUID, by: int) -> int:
        """Atomic decrement; returns new value."""
        return self._s.execute(
            update(VectorStoreFile)
            .where(VectorStoreFile.id == vsf_id)
            .values(pending_chunk_count=VectorStoreFile.pending_chunk_count - by)
            .returning(VectorStoreFile.pending_chunk_count)
        ).scalar_one()

    def mark_completed(self, vsf_id: UUID, completed_at: datetime) -> None:
        """Sets status=completed unless already failed (don't reverse a failure)."""
        self._s.execute(
            update(VectorStoreFile)
            .where(VectorStoreFile.id == vsf_id, VectorStoreFile.status != "failed")
            .values(status="completed", completed_at=completed_at)
        )

    def mark_failed(self, vsf_id: UUID, error: str) -> None:
        self._s.execute(
            update(VectorStoreFile)
            .where(VectorStoreFile.id == vsf_id)
            .values(status="failed", error=error)
        )
