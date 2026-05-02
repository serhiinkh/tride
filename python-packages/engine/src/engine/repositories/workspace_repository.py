from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import Workspace


class WorkspaceRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_id(self, workspace_id: UUID) -> Workspace | None:
        return self._s.execute(
            select(Workspace).where(Workspace.id == workspace_id)
        ).scalar_one_or_none()

    def find_by_name(self, name: str) -> Workspace | None:
        return self._s.execute(
            select(Workspace).where(Workspace.name == name)
        ).scalar_one_or_none()

    def list_all(self) -> list[Workspace]:
        return list(
            self._s.execute(select(Workspace).order_by(Workspace.created_at)).scalars()
        )

    def add(self, workspace: Workspace) -> None:
        self._s.add(workspace)
