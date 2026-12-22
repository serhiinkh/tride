from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import SuggestedUpdate


class SuggestedUpdateRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, suggested_update: SuggestedUpdate) -> None:
        self._s.add(suggested_update)

    def get(self, project_id: UUID, suggested_update_id: UUID) -> SuggestedUpdate | None:
        return self._s.execute(
            select(SuggestedUpdate).where(
                SuggestedUpdate.id == suggested_update_id,
                SuggestedUpdate.project_id == project_id,
            )
        ).scalar_one_or_none()

    def lock(self, project_id: UUID, suggested_update_id: UUID) -> SuggestedUpdate | None:
        """Hold the row until commit, so a suggestion is decided only once."""
        return self._s.execute(
            select(SuggestedUpdate)
            .where(
                SuggestedUpdate.id == suggested_update_id,
                SuggestedUpdate.project_id == project_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()

    def list_by_project(
        self,
        project_id: UUID,
        *,
        status: str | None = None,
        target_file_id: UUID | None = None,
        limit: int | None = None,
    ) -> list[SuggestedUpdate]:
        stmt = select(SuggestedUpdate).where(SuggestedUpdate.project_id == project_id)
        if status is not None:
            stmt = stmt.where(SuggestedUpdate.status == status)
        if target_file_id is not None:
            stmt = stmt.where(SuggestedUpdate.target_file_id == target_file_id)
        stmt = stmt.order_by(SuggestedUpdate.created_at.desc()).limit(limit)
        return list(self._s.execute(stmt).scalars())

    def set_status(
        self,
        suggested_update: SuggestedUpdate,
        *,
        status: str,
        changed_at: datetime,
    ) -> None:
        suggested_update.status = status
        suggested_update.updated_at = changed_at
        suggested_update.status_changed_at = changed_at
