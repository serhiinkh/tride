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
from engine.models import User, UserIdentity
from engine.repositories import UserIdentityRepository, UserRepository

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


class PasswordNotSetError(PermissionError):
    """Raised on password login for an account that only signs in through an
    identity provider."""


class NotInvitedError(PermissionError):
    """Raised on provider sign-in when the verified email has no account and no
    pending invitation. Signing in never creates an account by itself."""


class IdentityConflictError(PermissionError):
    """Raised on provider sign-in when the email's account is already linked to
    a different account at the same provider, or the email is ambiguous."""


class AuthService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._identities = UserIdentityRepository(session)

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
        if user.activated_at is None:
            # Pending invitation — surface a distinct error so the UI can guide
            # the user to their activation link or provider sign-in.
            raise AccountNotActivatedError(email)
        if user.password_hash is None:
            raise PasswordNotSetError(email)
        if not verify_password(password, user.password_hash):
            raise InvalidCredentialsError()
        token = issue_jwt(user.id)
        return UserDTO.model_validate(user), token

    def sign_in_with_identity(
        self,
        *,
        provider: str,
        issuer: str,
        subject: str,
        email: str,
        name: str | None,
    ) -> tuple[UserDTO, str]:
        """Sign in with a provider-verified identity (decision D-041).

        A known provider account signs in to its linked user. Otherwise the
        verified email must match exactly one existing or invited user, which
        is then linked. A pending invitation is activated. Returns (user, jwt).
        """
        now = datetime.now(timezone.utc)
        identity = self._identities.find(issuer=issuer, subject=subject)
        if identity is not None:
            user = self._users.find_by_id(identity.user_id)
            if user is None:
                raise NotInvitedError(email)
        else:
            matches = self._users.find_all_by_email_ci(email)
            if not matches and self.is_bootstrap():
                matches = [self._create_bootstrap_admin(email=email, name=name)]
            if not matches:
                raise NotInvitedError(email)
            if len(matches) > 1:
                log.warning("provider sign-in refused: email matches several users")
                raise IdentityConflictError(email)
            user = matches[0]
            if self._identities.find_for_user(user_id=user.id, provider=provider) is not None:
                # The user is linked to another account at this provider, so a
                # second account claiming the same email is refused.
                raise IdentityConflictError(email)
            identity = UserIdentity(
                user_id=user.id,
                provider=provider,
                issuer=issuer,
                subject=subject,
                email=email,
            )
            self._identities.add(identity)
            log.info("identity linked: provider=%s user=%s", provider, user.id)

        if user.activated_at is None:
            user.activated_at = now
            user.activation_token = None
            user.activation_token_hash = None
            user.activation_token_expires_at = None
            if not user.name and name:
                user.name = name
            log.info("invitation accepted through %s: user=%s", provider, user.id)
        identity.email = email
        identity.last_sign_in_at = now
        self._session.commit()
        return UserDTO.model_validate(user), issue_jwt(user.id)

    def _create_bootstrap_admin(self, *, email: str, name: str | None) -> User:
        """First provider sign-in on an empty install becomes the admin, like
        password registration does. `BOOTSTRAP_ADMIN_EMAIL` pins the email."""
        pinned = get_settings().bootstrap_admin_email.strip().lower()
        if pinned and email.strip().lower() != pinned:
            raise NotInvitedError(email)
        user = User(email=email, password_hash=None, name=name, is_admin=True, activated_at=None)
        self._users.add(user)
        self._session.flush()
        log.info("bootstrap admin created through provider sign-in: user=%s", user.id)
        return user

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

    def invite_for_sign_in(self, *, email: str) -> UserDTO:
        """Create a pending user without an activation link.

        Only a provider sign-in with this verified email can activate it, so
        nobody but the email's owner can claim the account (decision D-041).
        """
        if self._users.find_all_by_email_ci(email):
            raise EmailAlreadyExistsError(email)
        user = User(email=email, password_hash=None, name=None, is_admin=False, activated_at=None)
        self._users.add(user)
        self._session.commit()
        log.info("user invited for provider sign-in: email=%s", email)
        return UserDTO.model_validate(user)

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
