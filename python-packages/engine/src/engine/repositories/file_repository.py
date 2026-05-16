from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import File


class FileRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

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

    def update_content_metadata(self, file: File, *, sha256: str, byte_size: int) -> None:
        file.sha256 = sha256
        file.byte_size = byte_size

    def update_location_metadata(
        self,
        file: File,
        *,
        filename: str,
        folder_id: UUID | None,
        folder_path: str,
    ) -> None:
        file.filename = filename
        file.folder_id = folder_id
        file.folder_path = folder_path

    def delete(self, file: File) -> None:
        self._s.delete(file)
