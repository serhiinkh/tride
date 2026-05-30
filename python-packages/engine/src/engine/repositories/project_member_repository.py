from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.models import ProjectMember, User


class ProjectMemberRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find(self, project_id: UUID, user_id: UUID) -> ProjectMember | None:
        return self._s.execute(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user_id,
            )
        ).scalar_one_or_none()

    def list_by_project(self, project_id: UUID) -> list[tuple[ProjectMember, User]]:
        """Returns (membership, user) pairs for use in API responses."""
        rows = self._s.execute(
            select(ProjectMember, User)
            .join(User, User.id == ProjectMember.user_id)
            .where(ProjectMember.project_id == project_id)
            .order_by(ProjectMember.added_at.asc())
        ).all()
        return [(m, u) for m, u in rows]

    def count_owners(self, project_id: UUID, *, lock: bool = False) -> int:
        """Count owners of a project. When `lock=True`, locks the matching rows
        FOR UPDATE so concurrent demotions can't both pass a "is there at least
        one owner left?" check and remove the last owner.

        Postgres rejects FOR UPDATE on aggregate queries, so when locking we
        select the rows themselves and return the Python-side count."""
        if lock:
            rows = (
                self._s.execute(
                    select(ProjectMember.user_id)
                    .where(
                        ProjectMember.project_id == project_id,
                        ProjectMember.role == "owner",
                    )
                    .with_for_update()
                )
                .scalars()
                .all()
            )
            return len(rows)
        return self._s.execute(
            select(func.count())
            .select_from(ProjectMember)
            .where(
                ProjectMember.project_id == project_id,
                ProjectMember.role == "owner",
            )
        ).scalar_one()

    def add(self, member: ProjectMember) -> None:
        self._s.add(member)

    def delete(self, member: ProjectMember) -> None:
        self._s.delete(member)
