from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.auth.membership import MemberContext, require_project_member
from api.dependencies import get_proposed_update_service
from api.schemas import (
    ProposalStatus,
    ProposedUpdateCreate,
    ProposedUpdateOut,
    ProposedUpdateStatusUpdate,
)
from api.services import (
    ProposedUpdateInvalidError,
    ProposedUpdateNotFoundError,
    ProposedUpdateService,
)

router = APIRouter(
    prefix="/v1/projects/{project_id}/proposals",
    tags=["proposals"],
)


@router.post("", response_model=ProposedUpdateOut, status_code=status.HTTP_201_CREATED)
def create_proposal(
    body: ProposedUpdateCreate,
    member: MemberContext = Depends(require_project_member()),
    proposals: ProposedUpdateService = Depends(get_proposed_update_service),
) -> ProposedUpdateOut:
    try:
        dto = proposals.create(
            project_id=member.project_id,
            target_file_id=body.target_file_id,
            title=body.title,
            problem=body.problem,
            proposed_content=body.proposed_content,
            patch=body.patch,
            rationale=body.rationale,
            citations=body.citations,
        )
    except ProposedUpdateNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "target file not found")
    except ProposedUpdateInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _to_out(dto)


@router.get("", response_model=list[ProposedUpdateOut])
def list_proposals(
    status_filter: ProposalStatus | None = Query(default=None, alias="status"),
    member: MemberContext = Depends(require_project_member()),
    proposals: ProposedUpdateService = Depends(get_proposed_update_service),
) -> list[ProposedUpdateOut]:
    try:
        rows = proposals.list(member.project_id, status=status_filter)
    except ProposedUpdateInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return [_to_out(dto) for dto in rows]


@router.patch("/{proposal_id}", response_model=ProposedUpdateOut)
def update_proposal_status(
    proposal_id: UUID,
    body: ProposedUpdateStatusUpdate,
    member: MemberContext = Depends(require_project_member()),
    proposals: ProposedUpdateService = Depends(get_proposed_update_service),
) -> ProposedUpdateOut:
    try:
        dto = proposals.set_status(
            project_id=member.project_id,
            proposal_id=proposal_id,
            status=body.status,
        )
    except ProposedUpdateNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "proposal not found")
    except ProposedUpdateInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _to_out(dto)


def _to_out(dto) -> ProposedUpdateOut:
    return ProposedUpdateOut(
        id=dto.id,
        project_id=dto.project_id,
        target_file_id=dto.target_file_id,
        status=dto.status,
        title=dto.title,
        problem=dto.problem,
        proposed_content=dto.proposed_content,
        patch=dto.patch,
        rationale=dto.rationale,
        citations=dto.citations,
        source_client_id=dto.source_client_id,
        source_user_id=dto.source_user_id,
        created_at=dto.created_at,
        updated_at=dto.updated_at,
        status_changed_at=dto.status_changed_at,
    )
