from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from engine.auth.activation import hash_activation_token
from engine.auth.passwords import hash_password, verify_password
from engine.auth.tokens import issue_jwt
from engine.config import get_settings
from engine.dto import UserDTO
from engine.models import User
from engine.repositories import UserRepository

# Activation tokens are URL-safe random; ~32 bytes -> ~43 chars (well under DB limit).
_ACTIVATION_TOKEN_BYTES = 32
_ACTIVATION_TTL = timedelta(days=7)

log = logging.getLogger(__name__)


class EmailAlreadyExistsError(ValueError):
    """Raised when registering / inviting an email that already has an account."""


class InvalidCredentialsError(ValueError):
    """Raised on login when email or password don't match."""


class AccountNotActivatedError(PermissionError):
    """Raised on login when the account exists but the user hasn't set a password yet."""


class RegistrationClosedError(PermissionError):
    """Raised on direct /v1/auth/register after the bootstrap admin exists."""


class UserNotFoundError(LookupError):
    """Raised when looking up a user_id that no longer exists (e.g. token outlived account)."""


class InvalidActivationTokenError(ValueError):
    """Raised when an activation token is unknown, expired, or already consumed."""


class AuthService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._users = UserRepository(session)

    # --- registration / login ---

    def is_bootstrap(self) -> bool:
        """True iff no user has been created yet (open-register window)."""
        return self._users.count() == 0

    def register(self, *, email: str, password: str, name: str | None) -> UserDTO:
        """Bootstrap-only direct registration.

        After the first user exists, all account creation goes through the
        invitation flow (`invite` + `activate`). Direct register is closed.

        In cloud (where IAP may admit a whole domain) ``BOOTSTRAP_ADMIN_EMAIL``
        pins the admin slot — only that email can claim it during the
        empty-users-table window. Unset = first-registrant-wins (local dev).
        """
        if not self.is_bootstrap():
            raise RegistrationClosedError(
                "registration is invite only — ask an admin to invite you"
            )
        pinned = get_settings().bootstrap_admin_email.strip().lower()
        if pinned and email.strip().lower() != pinned:
            raise RegistrationClosedError(
                "this deployment pins the first admin to a specific email"
            )
        if self._users.find_by_email(email) is not None:
            raise EmailAlreadyExistsError(email)

        now = datetime.now(timezone.utc)
        user = User(
            email=email,
            password_hash=hash_password(password),
            name=name,
            is_admin=True,  # first user becomes admin
            activated_at=now,
        )
        self._users.add(user)
        self._session.commit()
        return UserDTO.model_validate(user)

    def login(self, *, email: str, password: str) -> tuple[UserDTO, str]:
        user = self._users.find_by_email(email)
        if user is None:
            raise InvalidCredentialsError()
        if user.activated_at is None or user.password_hash is None:
            # Pending invitation — surface a distinct error so the UI can guide
            # the user to re-open their activation link.
            raise AccountNotActivatedError(email)
        if not verify_password(password, user.password_hash):
            raise InvalidCredentialsError()
        token = issue_jwt(user.id)
        return UserDTO.model_validate(user), token

    def get_user(self, user_id: UUID) -> UserDTO:
        user = self._users.find_by_id(user_id)
        if user is None:
            raise UserNotFoundError(str(user_id))
        return UserDTO.model_validate(user)

    def update_profile(self, user_id: UUID, *, name: str) -> UserDTO:
        name = name.strip()
        if not name or len(name) > 255:
            raise ValueError("Name must contain 1 to 255 characters.")
        user = self._users.find_by_id(user_id)
        if user is None:
            raise UserNotFoundError(str(user_id))
        user.name = name
        self._session.commit()
        return UserDTO.model_validate(user)

    # --- invitations ---

    def invite(self, *, email: str) -> tuple[UserDTO, str]:
        """Create a pending user with an activation token. Returns (user, token).

        The caller is responsible for surfacing the activation link. It is never
        logged: the token lets whoever holds it set the account's password.
        """
        if self._users.find_by_email(email) is not None:
            raise EmailAlreadyExistsError(email)

        token = secrets.token_urlsafe(_ACTIVATION_TOKEN_BYTES)
        user = User(
            email=email,
            password_hash=None,
            name=None,
            is_admin=False,
            activation_token_hash=hash_activation_token(token),
            activation_token_expires_at=datetime.now(timezone.utc) + _ACTIVATION_TTL,
            activated_at=None,
        )
        self._users.add(user)
        self._session.commit()

        log.info("user invited: email=%s", email)
        return UserDTO.model_validate(user), token

    def regenerate_activation_token(self, *, user_id: UUID) -> str:
        """Issue a fresh activation token for a still-pending user, invalidating
        any prior token. Raises if the user has already activated."""
        user = self._users.find_by_id(user_id)
        if user is None:
            raise UserNotFoundError(str(user_id))
        if user.activated_at is not None:
            raise ValueError("user is already activated")

        token = secrets.token_urlsafe(_ACTIVATION_TOKEN_BYTES)
        user.activation_token_hash = hash_activation_token(token)
        user.activation_token = None  # deprecated plaintext column
        user.activation_token_expires_at = datetime.now(timezone.utc) + _ACTIVATION_TTL
        self._session.commit()
        log.info("invitation resent: email=%s", user.email)
        return token

    def check_activation_token(self, token: str) -> UserDTO:
        """Return the pending user if the token is valid, else raise.

        Used by the web UI to show the email on the activation page so the
        invitee can confirm before setting a password.
        """
        user = self._users.find_by_activation_token(token)
        if user is None or user.activated_at is not None:
            raise InvalidActivationTokenError("unknown or already-used token")
        if (
            user.activation_token_expires_at is not None
            and user.activation_token_expires_at < datetime.now(timezone.utc)
        ):
            raise InvalidActivationTokenError("activation link has expired")
        return UserDTO.model_validate(user)

    def activate(self, *, token: str, password: str, name: str | None) -> tuple[UserDTO, str]:
        """Consume an activation token: set password+name, stamp activated_at,
        clear the token, and issue a session JWT. Returns (user, jwt)."""
        user = self._users.find_by_activation_token(token)
        if user is None or user.activated_at is not None:
            raise InvalidActivationTokenError("unknown or already-used token")
        if (
            user.activation_token_expires_at is not None
            and user.activation_token_expires_at < datetime.now(timezone.utc)
        ):
            raise InvalidActivationTokenError("activation link has expired")

        user.password_hash = hash_password(password)
        user.name = name
        user.activation_token = None
        user.activation_token_hash = None
        user.activation_token_expires_at = None
        user.activated_at = datetime.now(timezone.utc)
        self._session.commit()

        jwt = issue_jwt(user.id)
        return UserDTO.model_validate(user), jwt
