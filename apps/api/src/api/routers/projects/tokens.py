"""Owner-managed project API tokens."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth.membership import MemberContext, Role, require_project_member
from api.dependencies import get_project_token_service
from api.schemas import ProjectTokenCreate, ProjectTokenCreatedOut, ProjectTokenOut
from api.services import (
    InvalidProjectTokenScopesError,
    ProjectTokenNotFoundError,
    ProjectTokenService,
)

router = APIRouter(
    prefix="/v1/projects/{project_id}/tokens",
    tags=["project-tokens"],
)


@router.get("", response_model=list[ProjectTokenOut])
def list_tokens(
    project_id: UUID,
    _: MemberContext = Depends(require_project_member(Role.owner)),
    svc: ProjectTokenService = Depends(get_project_token_service),
) -> list[ProjectTokenOut]:
    return [_to_out(t) for t in svc.list(project_id)]


@router.post("", response_model=ProjectTokenCreatedOut, status_code=status.HTTP_201_CREATED)
def create_token(
    project_id: UUID,
    body: ProjectTokenCreate,
    member: MemberContext = Depends(require_project_member(Role.owner)),
    svc: ProjectTokenService = Depends(get_project_token_service),
) -> ProjectTokenCreatedOut:
    try:
        token = svc.create(
            project_id=project_id,
            created_by_user_id=member.user.id,
            name=body.name,
            scopes=body.scopes,
            expires_at=body.expires_at,
        )
    except InvalidProjectTokenScopesError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    return _created_to_out(token)


@router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(
    project_id: UUID,
    token_id: UUID,
    _: MemberContext = Depends(require_project_member(Role.owner)),
    svc: ProjectTokenService = Depends(get_project_token_service),
) -> None:
    try:
        svc.revoke(project_id=project_id, token_id=token_id)
    except ProjectTokenNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "token not found")


def _to_out(token) -> ProjectTokenOut:
    return ProjectTokenOut(
        id=token.id,
        project_id=token.project_id,
        created_by_user_id=token.created_by_user_id,
        name=token.name,
        token_prefix=token.token_prefix,
        scopes=token.scopes,
        created_at=token.created_at,
        expires_at=token.expires_at,
        revoked_at=token.revoked_at,
        last_used_at=token.last_used_at,
    )


def _created_to_out(token) -> ProjectTokenCreatedOut:
    assert token.token is not None
    base = _to_out(token).model_dump()
    return ProjectTokenCreatedOut(**base, token=token.token)
