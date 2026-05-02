from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import File


class FileRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_sha(self, workspace_id: UUID, sha256: str) -> File | None:
        return self._s.execute(
            select(File).where(File.workspace_id == workspace_id, File.sha256 == sha256)
        ).scalar_one_or_none()

    def list_by_workspace(self, workspace_id: UUID) -> list[File]:
        return list(
            self._s.execute(
                select(File)
                .where(File.workspace_id == workspace_id)
                .order_by(File.created_at.desc())
            ).scalars()
        )

    def get(self, workspace_id: UUID, file_id: UUID) -> File | None:
        return self._s.execute(
            select(File).where(File.id == file_id, File.workspace_id == workspace_id)
        ).scalar_one_or_none()

    def get_by_id(self, file_id: UUID) -> File | None:
        """Workspace-agnostic lookup. Used by ingestion where the workspace was
        already enforced when the VSF was created."""
        return self._s.get(File, file_id)

    def add(self, file: File) -> None:
        self._s.add(file)

    def delete(self, file: File) -> None:
        self._s.delete(file)
