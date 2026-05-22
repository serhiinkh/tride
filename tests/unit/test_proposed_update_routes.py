from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

import api.routers.projects.proposals as proposals_router
from api.auth.membership import MemberContext, Role
from api.dto import ProposedUpdateDTO
from api.schemas import ProposedUpdateCreate, ProposedUpdateStatusUpdate
from api.services import ProposedUpdateNotFoundError
from engine.dto import UserDTO


def test_create_proposal_routes_to_authorized_project() -> None:
    project_id = uuid4()
    file_id = uuid4()
    service = FakeProposalService(
        proposal=_proposal(project_id=project_id, file_id=file_id)
    )

    response = proposals_router.create_proposal(
        body=ProposedUpdateCreate(
            target_file_id=file_id,
            title="Conflict",
            problem="Two files disagree.",
            proposed_content="Use the updated value.",
            citations=[{"chunk_id": "chunk-1"}],
        ),
        member=_member(project_id),
        proposals=service,
    )

    assert response.target_file_id == file_id
    assert response.status == "open"
    assert service.create_args == {
        "project_id": project_id,
        "target_file_id": file_id,
        "title": "Conflict",
        "problem": "Two files disagree.",
        "proposed_content": "Use the updated value.",
        "patch": None,
        "rationale": None,
        "citations": [{"chunk_id": "chunk-1"}],
    }


def test_create_proposal_returns_404_for_missing_target_file() -> None:
    service = FakeProposalService(create_error=ProposedUpdateNotFoundError("missing"))

    with pytest.raises(HTTPException) as exc:
        proposals_router.create_proposal(
            body=ProposedUpdateCreate(
                target_file_id=uuid4(),
                title="Conflict",
                problem="Missing file.",
                proposed_content="Update.",
            ),
            member=_member(uuid4()),
            proposals=service,
        )

    assert exc.value.status_code == 404


def test_update_proposal_status_returns_updated_record() -> None:
    project_id = uuid4()
    proposal_id = uuid4()
    service = FakeProposalService(
        proposal=_proposal(project_id=project_id, proposal_id=proposal_id, status="resolved")
    )

    response = proposals_router.update_proposal_status(
        proposal_id=proposal_id,
        body=ProposedUpdateStatusUpdate(status="resolved"),
        member=_member(project_id),
        proposals=service,
    )

    assert response.status == "resolved"
    assert service.status_args == (project_id, proposal_id, "resolved")


def test_list_proposals_filters_status() -> None:
    project_id = uuid4()
    service = FakeProposalService(proposals=[_proposal(project_id=project_id)])

    response = proposals_router.list_proposals(
        status_filter="open",
        member=_member(project_id),
        proposals=service,
    )

    assert len(response) == 1
    assert service.list_args == (project_id, "open")


class FakeProposalService:
    def __init__(
        self,
        *,
        proposal: ProposedUpdateDTO | None = None,
        proposals: list[ProposedUpdateDTO] | None = None,
        create_error: Exception | None = None,
        status_error: Exception | None = None,
    ) -> None:
        self.proposal = proposal
        self.proposals = proposals or ([] if proposal is None else [proposal])
        self.create_error = create_error
        self.status_error = status_error
        self.create_args: dict | None = None
        self.list_args: tuple[UUID, str | None] | None = None
        self.status_args: tuple[UUID, UUID, str] | None = None

    def create(self, **kwargs) -> ProposedUpdateDTO:
        self.create_args = kwargs
        if self.create_error:
            raise self.create_error
        assert self.proposal is not None
        return self.proposal

    def list(self, project_id: UUID, *, status: str | None = None):
        self.list_args = (project_id, status)
        return self.proposals

    def set_status(
        self,
        *,
        project_id: UUID,
        proposal_id: UUID,
        status: str,
    ) -> ProposedUpdateDTO:
        self.status_args = (project_id, proposal_id, status)
        if self.status_error:
            raise self.status_error
        assert self.proposal is not None
        return self.proposal


def _member(project_id: UUID) -> MemberContext:
    return MemberContext(
        user=UserDTO(
            id=uuid4(),
            email="member@example.com",
            name="Member",
            is_admin=False,
            created_at=datetime(2026, 5, 16, tzinfo=timezone.utc),
        ),
        project_id=project_id,
        role=Role.member,
    )


def _proposal(
    *,
    project_id: UUID,
    file_id: UUID | None = None,
    proposal_id: UUID | None = None,
    status: str = "open",
) -> ProposedUpdateDTO:
    now = datetime(2026, 5, 22, tzinfo=timezone.utc)
    return ProposedUpdateDTO(
        id=proposal_id or uuid4(),
        project_id=project_id,
        target_file_id=file_id or uuid4(),
        status=status,
        title="Conflict",
        problem="Problem",
        proposed_content="Resolution",
        patch=None,
        rationale=None,
        citations=[],
        source_client_id=None,
        source_user_id=None,
        created_at=now,
        updated_at=now,
        status_changed_at=now if status != "open" else None,
    )
