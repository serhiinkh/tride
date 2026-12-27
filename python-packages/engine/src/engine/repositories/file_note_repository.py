from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.models import FileNote


class FileNoteRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, note: FileNote) -> None:
        self._s.add(note)
        self._s.flush()

    def lock(self, project_id: UUID, file_id: UUID, note_id: UUID) -> FileNote | None:
        return self._s.execute(
            select(FileNote)
            .where(
                FileNote.id == note_id,
                FileNote.project_id == project_id,
                FileNote.file_id == file_id,
            )
            .with_for_update()
        ).scalar_one_or_none()

    def delete(self, note: FileNote) -> None:
        self._s.delete(note)

    def count_by_files(self, project_id: UUID, file_ids: Iterable[UUID]) -> dict[UUID, int]:
        """Files without notes are left out."""
        ids = list(set(file_ids))
        if not ids:
            return {}
        rows = self._s.execute(
            select(FileNote.file_id, func.count())
            .where(FileNote.project_id == project_id, FileNote.file_id.in_(ids))
            .group_by(FileNote.file_id)
        )
        return {file_id: count for file_id, count in rows}

    def list_by_files(self, project_id: UUID, file_ids: Iterable[UUID]) -> list[FileNote]:
        """Newest first."""
        ids = list(set(file_ids))
        if not ids:
            return []
        return list(
            self._s.scalars(
                select(FileNote)
                .where(FileNote.project_id == project_id, FileNote.file_id.in_(ids))
                .order_by(FileNote.created_at.desc(), FileNote.id)
            )
        )
