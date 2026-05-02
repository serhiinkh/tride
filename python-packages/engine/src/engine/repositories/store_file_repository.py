from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from engine.models import StoreFile


class StoreFileRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_id_in_project(
        self, project_id: UUID, store_file_id: UUID
    ) -> StoreFile | None:
        return self._s.execute(
            select(StoreFile).where(
                StoreFile.id == store_file_id,
                StoreFile.project_id == project_id,
            )
        ).scalar_one_or_none()

    def lock_by_id(self, store_file_id: UUID) -> StoreFile | None:
        """SELECT ... FOR UPDATE — used by ingestion to serialize processing."""
        return self._s.execute(
            select(StoreFile).where(StoreFile.id == store_file_id).with_for_update()
        ).scalar_one_or_none()

    def list_by_store(
        self,
        project_id: UUID,
        store_id: UUID,
        status: str | None = None,
    ) -> list[StoreFile]:
        stmt = (
            select(StoreFile)
            .where(
                StoreFile.project_id == project_id,
                StoreFile.store_id == store_id,
            )
            .order_by(StoreFile.created_at.desc())
        )
        if status is not None:
            stmt = stmt.where(StoreFile.status == status)
        return list(self._s.execute(stmt).scalars())

    def list_by_file(self, project_id: UUID, file_id: UUID) -> list[StoreFile]:
        return list(
            self._s.execute(
                select(StoreFile).where(
                    StoreFile.project_id == project_id,
                    StoreFile.file_id == file_id,
                )
            ).scalars()
        )

    def list_attached_store_ids_for_file(
        self, project_id: UUID, file_id: UUID
    ) -> list[UUID]:
        return list(
            self._s.execute(
                select(StoreFile.store_id).where(
                    StoreFile.project_id == project_id,
                    StoreFile.file_id == file_id,
                )
            ).scalars()
        )

    def add(self, store_file: StoreFile) -> None:
        self._s.add(store_file)

    def delete(self, store_file: StoreFile) -> None:
        self._s.delete(store_file)

    def delete_all_for_file(self, project_id: UUID, file_id: UUID) -> None:
        self._s.execute(
            delete(StoreFile).where(
                StoreFile.project_id == project_id,
                StoreFile.file_id == file_id,
            )
        )

    def set_attributes(self, store_file_id: UUID, attributes: dict) -> None:
        self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id)
            .values(attributes=attributes)
        )

    def set_pending_chunk_count(self, store_file_id: UUID, count: int) -> None:
        self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id)
            .values(pending_chunk_count=count)
        )

    def decrement_pending(self, store_file_id: UUID, by: int) -> int:
        """Atomic decrement; returns new value."""
        return self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id)
            .values(pending_chunk_count=StoreFile.pending_chunk_count - by)
            .returning(StoreFile.pending_chunk_count)
        ).scalar_one()

    def mark_completed(self, store_file_id: UUID, completed_at: datetime) -> None:
        """Sets status=completed unless already failed (don't reverse a failure)."""
        self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id, StoreFile.status != "failed")
            .values(status="completed", completed_at=completed_at)
        )

    def mark_failed(self, store_file_id: UUID, error: str) -> None:
        self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id)
            .values(status="failed", error=error)
        )
