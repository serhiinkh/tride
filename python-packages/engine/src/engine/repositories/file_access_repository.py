from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from engine.connectors.base import AccessEntry
from engine.models import FileAccess


class FileAccessRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def list_by_file(self, file_id: UUID) -> list[AccessEntry]:
        rows = self._s.execute(select(FileAccess).where(FileAccess.file_id == file_id)).scalars()
        return [AccessEntry(row.kind, row.value, row.expires_at) for row in rows]

    def replace(self, file_id: UUID, entries: Iterable[AccessEntry]) -> None:
        """Save the whole list, so an entry that is gone at the provider is gone here."""
        self._s.execute(delete(FileAccess).where(FileAccess.file_id == file_id))
        self._s.add_all(
            FileAccess(file_id=file_id, kind=e.kind, value=e.value, expires_at=e.expires_at)
            for e in entries
        )
        self._s.flush()
