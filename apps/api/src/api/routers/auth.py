"""Browser-session auth endpoints.

Two account-creation paths:
- `/v1/auth/register` — bootstrap only. Open while `users` is empty (first call
  creates the admin); 403 thereafter.
- `/v1/auth/activate` — invitation flow. The admin invites someone via
  `/v1/projects/{id}/members`; that creates a pending user with an activation
  token. The invitee sends the token + password here, gets logged in.

`/v1/auth/registration-status` exposes the bootstrap flag so the web UI can
decide whether `/register` should accept a password (bootstrap) or require an
invitation token (`/v1/auth/invitation/{token}` confirms the token first).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from api.auth.cookie import (
    clear_drive_grant_cookie,
    clear_session_cookie,
    current_user,
    set_session_cookie,
)
from api.auth.oidc import enabled_providers, password_sign_in_enabled
from api.dependencies import get_auth_service
from api.schemas import (
    ActivateRequest,
    InvitationOut,
    LoginRequest,
    RegisterRequest,
    RegistrationStatusOut,
    UserOut,
    ProfileUpdate,
)
from api.services.auth_service import (
    AccountNotActivatedError,
    AuthService,
    UserNotFoundError,
    EmailAlreadyExistsError,
    InvalidActivationTokenError,
    InvalidCredentialsError,
    PasswordNotSetError,
    RegistrationClosedError,
)
from engine.dto import UserDTO

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.get("/registration-status", response_model=RegistrationStatusOut)
def registration_status(
    auth: AuthService = Depends(get_auth_service),
) -> RegistrationStatusOut:
    return RegistrationStatusOut(bootstrap=auth.is_bootstrap())


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterRequest,
    response: Response,
    auth: AuthService = Depends(get_auth_service),
) -> UserOut:
    """Bootstrap registration. Auto-logs the new admin in by setting the
    session cookie, so the UI doesn't need a follow-up login round-trip."""
    _require_password_sign_in()
    try:
        dto = auth.register(email=body.email, password=body.password, name=body.name)
    except RegistrationClosedError as e:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(e))
    except EmailAlreadyExistsError:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")

    # Bootstrap admin → log them in immediately.
    _, token = auth.login(email=body.email, password=body.password)
    set_session_cookie(response, token)
    return _to_out(dto)


@router.get("/invitation/{token}", response_model=InvitationOut)
def get_invitation(
    token: str,
    auth: AuthService = Depends(get_auth_service),
) -> InvitationOut:
    """Resolve an activation token to its email so the activation form can
    confirm 'you're activating <email>'. Doesn't consume the token."""
    _require_password_sign_in()
    try:
        dto = auth.check_activation_token(token)
    except InvalidActivationTokenError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return InvitationOut(email=dto.email)


@router.post("/activate", response_model=UserOut)
def activate(
    body: ActivateRequest,
    response: Response,
    auth: AuthService = Depends(get_auth_service),
) -> UserOut:
    """Consume an activation token, set password+name, and log the user in."""
    _require_password_sign_in()
    try:
        dto, token = auth.activate(token=body.token, password=body.password, name=body.name)
    except InvalidActivationTokenError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    set_session_cookie(response, token)
    return _to_out(dto)


@router.post("/login", response_model=UserOut)
def login(
    body: LoginRequest,
    response: Response,
    auth: AuthService = Depends(get_auth_service),
) -> UserOut:
    _require_password_sign_in()
    try:
        dto, token = auth.login(email=body.email, password=body.password)
    except AccountNotActivatedError:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This account isn't activated yet. Open your invitation link, or sign in with your identity provider if one is offered.",
        )
    except PasswordNotSetError:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This account has no password. Sign in with your identity provider instead.",
        )
    except InvalidCredentialsError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    set_session_cookie(response, token)
    return _to_out(dto)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    clear_session_cookie(response)
    clear_drive_grant_cookie(response)


@router.get("/me", response_model=UserOut)
def me(user: UserDTO = Depends(current_user)) -> UserOut:
    return _to_out(user)


@router.patch("/me", response_model=UserOut)
def update_profile(
    body: ProfileUpdate,
    user: UserDTO = Depends(current_user),
    auth: AuthService = Depends(get_auth_service),
) -> UserOut:
    try:
        return _to_out(auth.update_profile(user.id, name=body.name))
    except UserNotFoundError as exc:
        raise HTTPException(404, "User not found") from exc


def _require_password_sign_in() -> None:
    """Password sign-in, password registration and activation links are off
    while a provider or IAP identifies people (decisions D-041 and D-089)."""
    if password_sign_in_enabled():
        return
    names = " or ".join(p.label for p in enabled_providers()) or "Google"
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        f"Password sign-in is turned off. Continue with {names} instead.",
    )


def _to_out(dto: UserDTO) -> UserOut:
    return UserOut(
        avatar_url=dto.avatar_url,
        id=dto.id,
        email=dto.email,
        name=dto.name,
        is_admin=dto.is_admin,
        created_at=dto.created_at,
    )
