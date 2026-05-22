from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import ProposedUpdate


class ProposedUpdateRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, proposal: ProposedUpdate) -> None:
        self._s.add(proposal)

    def get(self, project_id: UUID, proposal_id: UUID) -> ProposedUpdate | None:
        return self._s.execute(
            select(ProposedUpdate).where(
                ProposedUpdate.id == proposal_id,
                ProposedUpdate.project_id == project_id,
            )
        ).scalar_one_or_none()

    def list_by_project(
        self,
        project_id: UUID,
        *,
        status: str | None = None,
    ) -> list[ProposedUpdate]:
        stmt = select(ProposedUpdate).where(ProposedUpdate.project_id == project_id)
        if status is not None:
            stmt = stmt.where(ProposedUpdate.status == status)
        return list(
            self._s.execute(
                stmt.order_by(ProposedUpdate.created_at.desc())
            ).scalars()
        )

    def set_status(
        self,
        proposal: ProposedUpdate,
        *,
        status: str,
        changed_at: datetime,
    ) -> None:
        proposal.status = status
        proposal.updated_at = changed_at
        proposal.status_changed_at = changed_at
