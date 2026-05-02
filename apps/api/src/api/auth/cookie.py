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


def optional_current_user(
    request: Request,
    auth: AuthService = Depends(get_auth_service),
) -> UserDTO | None:
    """Like `current_user` but returns None instead of raising on missing/invalid cookie.

    Used by /v1/auth/register to distinguish bootstrap (no cookie) from invite
    (cookie present, must be admin)."""
    settings = get_settings()
    token = request.cookies.get(settings.jwt_cookie_name)
    if not token:
        return None
    try:
        user_id = verify_jwt(token)
        return auth.get_user(user_id)
    except (InvalidTokenError, UserNotFoundError):
        return None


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
