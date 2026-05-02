from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import Project, ProjectMember


class ProjectRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, project_id: UUID) -> Project | None:
        return self._s.get(Project, project_id)

    def list_for_user(self, user_id: UUID) -> list[Project]:
        """Projects the user is a member of, newest first."""
        return list(
            self._s.execute(
                select(Project)
                .join(ProjectMember, ProjectMember.project_id == Project.id)
                .where(ProjectMember.user_id == user_id)
                .order_by(Project.created_at.desc())
            ).scalars()
        )

    def add(self, project: Project) -> None:
        self._s.add(project)

    def delete(self, project: Project) -> None:
        self._s.delete(project)
