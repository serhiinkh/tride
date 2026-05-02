"""Browser-session auth endpoints.

`/v1/auth/register` is open while the `users` table is empty (bootstrap path);
afterwards it requires an admin's session cookie. `/v1/auth/login` issues a
JWT and sets it as an HttpOnly cookie. `/v1/auth/logout` clears the cookie.
`/v1/auth/me` returns the current user.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from api.auth.cookie import (
    clear_session_cookie,
    current_user,
    optional_current_user,
    set_session_cookie,
)
from api.dependencies import get_auth_service
from api.schemas import LoginRequest, RegisterRequest, UserOut
from api.services.auth_service import (
    AuthService,
    EmailAlreadyExistsError,
    InvalidCredentialsError,
    RegistrationClosedError,
)
from engine.dto import UserDTO

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterRequest,
    actor: UserDTO | None = Depends(optional_current_user),
    auth: AuthService = Depends(get_auth_service),
) -> UserOut:
    try:
        dto = auth.register(
            email=body.email, password=body.password, name=body.name, actor=actor
        )
    except RegistrationClosedError as e:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(e))
    except EmailAlreadyExistsError:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")
    return _to_out(dto)


@router.post("/login", response_model=UserOut)
def login(
    body: LoginRequest,
    response: Response,
    auth: AuthService = Depends(get_auth_service),
) -> UserOut:
    try:
        dto, token = auth.login(email=body.email, password=body.password)
    except InvalidCredentialsError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    set_session_cookie(response, token)
    return _to_out(dto)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    clear_session_cookie(response)


@router.get("/me", response_model=UserOut)
def me(user: UserDTO = Depends(current_user)) -> UserOut:
    return _to_out(user)


def _to_out(dto: UserDTO) -> UserOut:
    return UserOut(
        id=dto.id,
        email=dto.email,
        name=dto.name,
        is_admin=dto.is_admin,
        created_at=dto.created_at,
    )
