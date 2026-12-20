from uuid import UUID
from sqlalchemy import select
from sqlalchemy.orm import Session
from engine.models import Project, ProjectMember, User


class AvatarRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, kind: str, owner_id: UUID, *, lock: bool = False):
        model = Project if kind == "projects" else User
        stmt = select(model).where(model.id == owner_id)
        if lock:
            stmt = stmt.with_for_update()
        return self.session.scalar(stmt)

    def can_view_user(self, viewer_id: UUID, user_id: UUID) -> bool:
        if viewer_id == user_id:
            return True
        shared = select(ProjectMember.project_id).where(ProjectMember.user_id == viewer_id)
        return (
            self.session.scalar(
                select(ProjectMember.user_id)
                .where(ProjectMember.user_id == user_id, ProjectMember.project_id.in_(shared))
                .limit(1)
            )
            is not None
        )
