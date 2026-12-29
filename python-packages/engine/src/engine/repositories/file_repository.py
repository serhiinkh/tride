from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from engine.models import File, StoreFile


class FileRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def list_by_project(self, project_id: UUID, *, active_only: bool = False) -> list[File]:
        stmt = select(File).where(File.project_id == project_id)
        if active_only:
            stmt = stmt.where(File.archived_at.is_(None))
        return list(self._s.execute(stmt.order_by(File.created_at.desc())).scalars())

    def get(self, project_id: UUID, file_id: UUID, *, active_only: bool = False) -> File | None:
        stmt = select(File).where(File.id == file_id, File.project_id == project_id)
        if active_only:
            stmt = stmt.where(File.archived_at.is_(None))
        return self._s.execute(stmt).scalar_one_or_none()

    def find_upload_by_name(
        self, project_id: UUID, folder_id: UUID | None, filename: str
    ) -> File | None:
        """An active uploaded file with this name in this folder, ignoring case."""
        return self._s.execute(
            select(File)
            .where(
                File.project_id == project_id,
                File.folder_id.is_(None) if folder_id is None else File.folder_id == folder_id,
                func.lower(File.filename) == func.lower(filename),
                File.source_type == "direct_upload",
                File.archived_at.is_(None),
            )
            .order_by(File.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()

    def lock(self, project_id: UUID, file_id: UUID) -> File | None:
        """Read the current row and hold it until commit, so concurrent edits
        and decisions on one file run one after another."""
        return self._s.execute(
            select(File)
            .where(File.id == file_id, File.project_id == project_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()

    def list_in_subtree(self, project_id: UUID, folder_path: str, *, archived: bool) -> list[File]:
        archived_filter = File.archived_at.is_not(None) if archived else File.archived_at.is_(None)
        return list(
            self._s.execute(
                select(File).where(
                    File.project_id == project_id,
                    File.folder_path.like(folder_path + "%"),
                    archived_filter,
                )
            ).scalars()
        )

    def get_by_id(self, file_id: UUID) -> File | None:
        """Project-agnostic lookup. Used by ingestion where the project was
        already enforced when the StoreFile was created."""
        return self._s.get(File, file_id)

    def find_many_by_ids(self, file_ids: list[UUID]) -> list[File]:
        """Bulk lookup used to build citations: hits give us file_ids, we need
        filenames in one round-trip rather than N."""
        if not file_ids:
            return []
        return list(self._s.execute(select(File).where(File.id.in_(file_ids))).scalars())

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

    def set_archived_at(self, file: File, archived_at: datetime | None) -> None:
        file.archived_at = archived_at

    def delete_many(self, file_ids: list[UUID]) -> None:
        """Their notes, metadata, sharing lists and suggested updates go with them."""
        self._s.execute(delete(StoreFile).where(StoreFile.file_id.in_(file_ids)))
        self._s.execute(delete(File).where(File.id.in_(file_ids)))

    def visible_ids(self, project_id: UUID, *, among: list[UUID]) -> set[UUID]:
        """Those of these files that this session may read."""
        if not among:
            return set()
        return set(
            self._s.scalars(
                select(File.id).where(File.project_id == project_id, File.id.in_(among))
            )
        )

    def delete(self, file: File) -> None:
        self._s.delete(file)
