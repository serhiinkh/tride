"""Bearer-token auth for project-scoped read APIs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status

from api.dependencies import (
    get_auth_service,
    get_project_member_repository,
    get_project_repository,
    get_project_token_repository,
)
from api.auth.project_ref import resolve_project_ref_or_404
from api.services.auth_service import AuthService, UserNotFoundError
from engine.auth.project_tokens import hash_project_token
from engine.auth.tokens import InvalidTokenError, verify_jwt
from engine.config import get_settings
from engine.dto import UserDTO
from engine.models import ProjectToken
from engine.repositories import (
    ProjectMemberRepository,
    ProjectRepository,
    ProjectTokenRepository,
)


@dataclass(frozen=True)
class ProjectAccessContext:
    project_id: UUID
    kind: str
    user: UserDTO | None = None
    token_id: UUID | None = None
    scopes: tuple[str, ...] = ()


def require_project_read_access(required_scope: str):
    """Allow either cookie-authenticated project members or scoped bearer tokens."""

    def _dep(
        project_id: str,
        request: Request,
        auth: AuthService = Depends(get_auth_service),
        members: ProjectMemberRepository = Depends(get_project_member_repository),
        projects: ProjectRepository = Depends(get_project_repository),
        tokens: ProjectTokenRepository = Depends(get_project_token_repository),
    ) -> ProjectAccessContext:
        project = resolve_project_ref_or_404(project_id, projects)
        bearer = _bearer_token(request)
        if bearer is not None:
            token = _validate_project_token(
                bearer,
                project_id=project.id,
                required_scope=required_scope,
                tokens=tokens,
            )
            return ProjectAccessContext(
                project_id=project.id,
                kind="token",
                token_id=token.id,
                scopes=tuple(token.scopes),
            )
        user = _current_cookie_user(request, auth)
        membership = members.find(project.id, user.id)
        if membership is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
        return ProjectAccessContext(project_id=project.id, kind="user", user=user)

    return _dep


def _bearer_token(request: Request) -> str | None:
    authorization = request.headers.get("authorization")
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def _validate_project_token(
    raw_token: str,
    *,
    project_id: UUID,
    required_scope: str,
    tokens: ProjectTokenRepository,
) -> ProjectToken:
    row = tokens.find_by_hash(hash_project_token(raw_token))
    now = datetime.now(timezone.utc)
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid project token")
    if row.project_id != project_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid project token")
    if row.revoked_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "project token revoked")
    if row.expires_at is not None and _as_aware(row.expires_at) <= now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "project token expired")
    if required_scope not in row.scopes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"requires scope: {required_scope}")
    tokens.touch_last_used(row, now)
    return row


def _current_cookie_user(request: Request, auth: AuthService) -> UserDTO:
    settings = get_settings()
    token = request.cookies.get(settings.jwt_cookie_name)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated")
    try:
        user_id = verify_jwt(token)
        return auth.get_user(user_id)
    except InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired session")
    except UserNotFoundError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session user no longer exists")


def _as_aware(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)
