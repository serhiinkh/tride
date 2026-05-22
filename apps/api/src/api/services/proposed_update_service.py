from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto import ProposedUpdateDTO
from api.repositories import ProposedUpdateRepository
from engine.models import ProposedUpdate
from engine.repositories import FileRepository

ProposalStatus = Literal["open", "resolved", "dismissed"]
PROPOSAL_STATUSES: set[str] = {"open", "resolved", "dismissed"}


class ProposedUpdateNotFoundError(LookupError):
    pass


class ProposedUpdateInvalidError(ValueError):
    pass


class ProposedUpdateService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._files = FileRepository(session)
        self._proposals = ProposedUpdateRepository(session)

    def create(
        self,
        *,
        project_id: UUID,
        target_file_id: UUID,
        title: str,
        problem: str,
        proposed_content: str | None = None,
        patch: str | None = None,
        rationale: str | None = None,
        citations: list[dict[str, Any]] | None = None,
        source_client_id: str | None = None,
        source_user_id: UUID | None = None,
    ) -> ProposedUpdateDTO:
        if self._files.get(project_id, target_file_id) is None:
            raise ProposedUpdateNotFoundError(str(target_file_id))
        if not (proposed_content or patch):
            raise ProposedUpdateInvalidError("proposed_content or patch is required")
        now = _now()
        proposal = ProposedUpdate(
            project_id=project_id,
            target_file_id=target_file_id,
            status="open",
            title=title,
            problem=problem,
            proposed_content=proposed_content,
            patch=patch,
            rationale=rationale,
            citations=citations or [],
            source_client_id=source_client_id,
            source_user_id=source_user_id,
            updated_at=now,
        )
        self._proposals.add(proposal)
        self._session.commit()
        self._session.refresh(proposal)
        return ProposedUpdateDTO.model_validate(proposal)

    def list(
        self,
        project_id: UUID,
        *,
        status: ProposalStatus | None = None,
    ) -> list[ProposedUpdateDTO]:
        if status is not None and status not in PROPOSAL_STATUSES:
            raise ProposedUpdateInvalidError("invalid proposal status")
        return [
            ProposedUpdateDTO.model_validate(row)
            for row in self._proposals.list_by_project(project_id, status=status)
        ]

    def set_status(
        self,
        *,
        project_id: UUID,
        proposal_id: UUID,
        status: ProposalStatus,
    ) -> ProposedUpdateDTO:
        if status not in PROPOSAL_STATUSES:
            raise ProposedUpdateInvalidError("invalid proposal status")
        proposal = self._proposals.get(project_id, proposal_id)
        if proposal is None:
            raise ProposedUpdateNotFoundError(str(proposal_id))
        self._proposals.set_status(proposal, status=status, changed_at=_now())
        self._session.commit()
        self._session.refresh(proposal)
        return ProposedUpdateDTO.model_validate(proposal)


def _now() -> datetime:
    return datetime.now(timezone.utc)
