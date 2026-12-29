from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import Project, ProjectMember


class ProjectRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, project_id: UUID) -> Project | None:
        return self._s.get(Project, project_id)

    def get_by_slug(self, slug: str) -> Project | None:
        return self._s.execute(select(Project).where(Project.slug == slug)).scalar_one_or_none()

    def get_by_ref(self, project_ref: str) -> Project | None:
        try:
            project_id = UUID(project_ref)
        except ValueError:
            return self.get_by_slug(project_ref)
        return self.get(project_id) or self.get_by_slug(project_ref)

    def list_for_user(self, user_id: UUID) -> list[tuple[Project, str]]:
        """Projects the user is a member of, newest first.

        Returns (project, role) tuples so the API can surface the caller's role
        on each project without an N+1 lookup.
        """
        rows = self._s.execute(
            select(Project, ProjectMember.role)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(ProjectMember.user_id == user_id)
            .order_by(Project.created_at.desc())
        ).all()
        return [(project, role) for project, role in rows]

    def add(self, project: Project) -> None:
        self._s.add(project)

    def lock(self, project_id: UUID) -> Project | None:
        """Waits for a transaction that is deleting the project."""
        return self._s.execute(
            select(Project).where(Project.id == project_id).with_for_update()
        ).scalar_one_or_none()

    def delete(self, project: Project) -> None:
        self._s.delete(project)

    def mark_knowledge_review_run(self, project: Project, reviewed_at: datetime) -> None:
        project.knowledge_review_last_run_at = reviewed_at
