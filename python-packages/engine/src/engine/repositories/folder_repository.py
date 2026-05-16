from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from engine.models import Folder


class FolderRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_id(self, folder_id: UUID) -> Folder | None:
        return self._s.get(Folder, folder_id)

    def list_by_project(self, project_id: UUID) -> list[Folder]:
        return list(
            self._s.execute(
                select(Folder)
                .where(Folder.project_id == project_id)
                .order_by(Folder.path.asc())
            ).scalars()
        )

    def add(self, folder: Folder) -> None:
        self._s.add(folder)

    def delete(self, folder: Folder) -> None:
        self._s.delete(folder)

    def rewrite_path_prefix(
        self, project_id: UUID, old_prefix: str, new_prefix: str
    ) -> None:
        """Rewrite ``path``/``folder_path`` for all rows whose path starts with
        ``old_prefix``. Used by rename to fix up the renamed folder *and* every
        descendant folder + every file inside the subtree, in one transaction.

        Raw SQL because SQLAlchemy's ORM `update()` doesn't compose a per-row
        substring expression cleanly across two tables in one pass.
        """
        self._s.execute(
            text(
                "UPDATE folders SET path = :new || substring(path FROM length(:old) + 1), "
                "updated_at = now() "
                "WHERE project_id = :pid AND path LIKE :old || '%'"
            ),
            {"new": new_prefix, "old": old_prefix, "pid": project_id},
        )
        self._s.execute(
            text(
                "UPDATE files SET folder_path = :new || substring(folder_path FROM length(:old) + 1) "
                "WHERE project_id = :pid AND folder_path LIKE :old || '%'"
            ),
            {"new": new_prefix, "old": old_prefix, "pid": project_id},
        )
