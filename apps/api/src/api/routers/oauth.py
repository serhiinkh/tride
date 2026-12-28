from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.auth.cookie import current_user
from api.auth.oauth_provider import (
    OAuthConnectedAppService,
    OAuthConsentService,
    OAuthProjectNotAllowedError,
    OAuthRequestNotFoundError,
    OAuthScopesNotAllowedError,
)
from api.dependencies import get_session
from engine.dto import UserDTO

router = APIRouter(prefix="/v1/oauth", tags=["oauth"])


class OAuthClientOut(BaseModel):
    client_id: str
    client_name: str


class OAuthProjectOut(BaseModel):
    id: UUID
    slug: str
    name: str
    role: str


class OAuthConsentRequestOut(BaseModel):
    id: UUID
    client: OAuthClientOut
    scopes: list[str]
    projects: list[OAuthProjectOut]
    expires_at: str


class OAuthApproveRequest(BaseModel):
    project_id: UUID
    # What the person allows. Without it, everything the agent asked for.
    scopes: list[str] | None = None


class OAuthRedirectOut(BaseModel):
    redirect_url: str


class OAuthConnectedAppOut(BaseModel):
    id: UUID
    client_id: str
    client_name: str
    project_id: UUID
    project_slug: str
    project_name: str
    scopes: list[str]
    granted_at: str
    expires_at: str
    last_used_at: str | None


@router.get("/requests/{request_id}", response_model=OAuthConsentRequestOut)
def get_request(
    request_id: UUID,
    user: UserDTO = Depends(current_user),
    session: Session = Depends(get_session),
) -> OAuthConsentRequestOut:
    try:
        dto = OAuthConsentService(session).get_request(request_id, user.id)
    except OAuthRequestNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OAuth request not found or expired")
    return OAuthConsentRequestOut(
        id=dto.id,
        client=OAuthClientOut(
            client_id=dto.client.client_id,
            client_name=dto.client.client_name,
        ),
        scopes=dto.scopes,
        projects=[
            OAuthProjectOut(id=p.id, slug=p.slug, name=p.name, role=p.role) for p in dto.projects
        ],
        expires_at=dto.expires_at.isoformat(),
    )


@router.post("/requests/{request_id}/approve", response_model=OAuthRedirectOut)
def approve(
    request_id: UUID,
    body: OAuthApproveRequest,
    user: UserDTO = Depends(current_user),
    session: Session = Depends(get_session),
) -> OAuthRedirectOut:
    try:
        dto = OAuthConsentService(session).approve(
            request_id, user.id, body.project_id, body.scopes
        )
    except OAuthRequestNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OAuth request not found or expired")
    except OAuthProjectNotAllowedError:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "project not allowed")
    except OAuthScopesNotAllowedError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "the agent did not ask for this access")
    return OAuthRedirectOut(redirect_url=dto.redirect_url)


@router.get("/connected-apps", response_model=list[OAuthConnectedAppOut])
def list_connected_apps(
    user: UserDTO = Depends(current_user),
    session: Session = Depends(get_session),
) -> list[OAuthConnectedAppOut]:
    return [
        OAuthConnectedAppOut(
            id=app.id,
            client_id=app.client_id,
            client_name=app.client_name,
            project_id=app.project_id,
            project_slug=app.project_slug,
            project_name=app.project_name,
            scopes=app.scopes,
            granted_at=app.granted_at.isoformat(),
            expires_at=app.expires_at.isoformat(),
            last_used_at=app.last_used_at.isoformat() if app.last_used_at else None,
        )
        for app in OAuthConnectedAppService(session).list(user.id)
    ]


@router.delete("/connected-apps/{grant_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_grant(
    grant_id: UUID,
    user: UserDTO = Depends(current_user),
    session: Session = Depends(get_session),
) -> None:
    try:
        OAuthConnectedAppService(session).revoke_grant(user.id, grant_id)
    except OAuthRequestNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected app not found")


@router.delete(
    "/connected-apps/{client_id}/projects/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_connected_app(
    client_id: str,
    project_id: UUID,
    user: UserDTO = Depends(current_user),
    session: Session = Depends(get_session),
) -> None:
    try:
        OAuthConnectedAppService(session).revoke(user.id, client_id, project_id)
    except OAuthRequestNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected app not found")


@router.post("/requests/{request_id}/deny", response_model=OAuthRedirectOut)
def deny(
    request_id: UUID,
    _: UserDTO = Depends(current_user),
    session: Session = Depends(get_session),
) -> OAuthRedirectOut:
    try:
        dto = OAuthConsentService(session).deny(request_id)
    except OAuthRequestNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OAuth request not found or expired")
    return OAuthRedirectOut(redirect_url=dto.redirect_url)
