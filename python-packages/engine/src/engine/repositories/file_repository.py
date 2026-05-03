from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import File


class FileRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_sha(self, project_id: UUID, sha256: str) -> File | None:
        return self._s.execute(
            select(File).where(File.project_id == project_id, File.sha256 == sha256)
        ).scalar_one_or_none()

    def list_by_project(self, project_id: UUID) -> list[File]:
        return list(
            self._s.execute(
                select(File)
                .where(File.project_id == project_id)
                .order_by(File.created_at.desc())
            ).scalars()
        )

    def get(self, project_id: UUID, file_id: UUID) -> File | None:
        return self._s.execute(
            select(File).where(File.id == file_id, File.project_id == project_id)
        ).scalar_one_or_none()

    def get_by_id(self, file_id: UUID) -> File | None:
        """Project-agnostic lookup. Used by ingestion where the project was
        already enforced when the StoreFile was created."""
        return self._s.get(File, file_id)

    def find_many_by_ids(self, file_ids: list[UUID]) -> list[File]:
        """Bulk lookup used to build citations: hits give us file_ids, we need
        filenames in one round-trip rather than N."""
        if not file_ids:
            return []
        return list(
            self._s.execute(select(File).where(File.id.in_(file_ids))).scalars()
        )

    def add(self, file: File) -> None:
        self._s.add(file)

    def delete(self, file: File) -> None:
        self._s.delete(file)
