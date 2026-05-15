from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import ProjectToken


class ProjectTokenRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, token: ProjectToken) -> None:
        self._s.add(token)

    def get(self, project_id: UUID, token_id: UUID) -> ProjectToken | None:
        return self._s.execute(
            select(ProjectToken).where(
                ProjectToken.project_id == project_id,
                ProjectToken.id == token_id,
            )
        ).scalar_one_or_none()

    def find_by_hash(self, token_hash: str) -> ProjectToken | None:
        return self._s.execute(
            select(ProjectToken).where(ProjectToken.token_hash == token_hash)
        ).scalar_one_or_none()

    def list_by_project(self, project_id: UUID) -> list[ProjectToken]:
        return list(
            self._s.execute(
                select(ProjectToken)
                .where(ProjectToken.project_id == project_id)
                .order_by(ProjectToken.created_at.desc())
            ).scalars()
        )

    def touch_last_used(self, token: ProjectToken, when: datetime) -> None:
        token.last_used_at = when
        self._s.commit()
