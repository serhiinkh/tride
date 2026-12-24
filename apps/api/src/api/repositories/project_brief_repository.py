from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.models import ProjectBrief


class ProjectBriefRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, project_id: UUID) -> ProjectBrief | None:
        return self._s.execute(
            select(ProjectBrief).where(ProjectBrief.project_id == project_id)
        ).scalar_one_or_none()

    def upsert(
        self,
        project_id: UUID,
        *,
        fingerprint: str,
        title: str | None,
        overview: str,
        questions: list[str],
    ) -> None:
        values = {
            "project_id": project_id,
            "fingerprint": fingerprint,
            "title": title,
            "overview": overview,
            "questions": questions,
        }
        stmt = insert(ProjectBrief).values(**values)
        self._s.execute(
            stmt.on_conflict_do_update(
                index_elements=[ProjectBrief.project_id],
                set_={**values, "generated_at": func.now()},
            )
        )
