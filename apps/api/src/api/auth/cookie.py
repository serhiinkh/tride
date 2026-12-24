"""Cookie-based session authentication for browser clients.

`current_user` resolves the user from the HttpOnly session cookie set on
login. Most data routes go through `api.auth.membership.require_project_member`
which builds on top of this and additionally verifies project membership and
role.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, Response, status

from api.dependencies import get_auth_service
from api.services.auth_service import AuthService, UserNotFoundError
from engine.auth.tokens import InvalidTokenError, verify_jwt
from engine.config import get_settings
from engine.dto import UserDTO

# Holds the user's Drive credentials (encrypted, signed, bound to user and
# project) between the consent popup and the folder browser. Strict, HttpOnly
# and scoped to project API routes, so scripts never see it. The path covers all
# projects because the browser may address one by ID or by slug.
DRIVE_GRANT_COOKIE = "tride_drive_grant"
_DRIVE_GRANT_PATH = "/v1/projects"
_DRIVE_GRANT_MINUTES = 20


def current_user(
    request: Request,
    auth: AuthService = Depends(get_auth_service),
) -> UserDTO:
    """FastAPI dependency: requires a valid session cookie, returns the user."""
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


def set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.jwt_cookie_name,
        value=token,
        max_age=settings.jwt_expiry_minutes * 60,
        httponly=True,
        secure=settings.jwt_cookie_secure,
        samesite="strict",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.jwt_cookie_name,
        path="/",
        httponly=True,
        secure=settings.jwt_cookie_secure,
        samesite="strict",
    )


def set_drive_grant_cookie(response: Response, grant: str) -> None:
    response.set_cookie(
        key=DRIVE_GRANT_COOKIE,
        value=grant,
        max_age=_DRIVE_GRANT_MINUTES * 60,
        httponly=True,
        secure=get_settings().jwt_cookie_secure,
        samesite="strict",
        path=_DRIVE_GRANT_PATH,
    )


def clear_drive_grant_cookie(response: Response) -> None:
    response.delete_cookie(
        key=DRIVE_GRANT_COOKIE,
        path=_DRIVE_GRANT_PATH,
        httponly=True,
        secure=get_settings().jwt_cookie_secure,
        samesite="strict",
    )
