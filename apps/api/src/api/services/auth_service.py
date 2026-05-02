from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from engine.auth.passwords import hash_password, verify_password
from engine.auth.tokens import issue_jwt
from engine.dto import UserDTO
from engine.models import User
from engine.repositories import UserRepository


class EmailAlreadyExistsError(ValueError):
    """Raised when registering with an email that already has an account."""


class InvalidCredentialsError(ValueError):
    """Raised on login when email or password don't match."""


class RegistrationClosedError(PermissionError):
    """Raised when a non-admin tries to register a new user after bootstrap."""


class UserNotFoundError(LookupError):
    """Raised when looking up a user_id that no longer exists (e.g. token outlived account)."""


class AuthService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._users = UserRepository(session)

    def register(
        self,
        *,
        email: str,
        password: str,
        name: str | None,
        actor: UserDTO | None = None,
    ) -> UserDTO:
        """Create a new user.

        - If no users exist yet (`actor is None` and table is empty), the new user
          becomes admin (bootstrap path).
        - Otherwise, `actor` must be an admin (admin-only invite path).
        """
        existing_user_count = self._users.count()

        if existing_user_count == 0:
            is_admin = True
        else:
            if actor is None or not actor.is_admin:
                raise RegistrationClosedError(
                    "registration requires an admin once the first user exists"
                )
            is_admin = False

        if self._users.find_by_email(email) is not None:
            raise EmailAlreadyExistsError(email)

        user = User(
            email=email,
            password_hash=hash_password(password),
            name=name,
            is_admin=is_admin,
        )
        self._users.add(user)
        self._session.commit()
        return UserDTO.model_validate(user)

    def login(self, *, email: str, password: str) -> tuple[UserDTO, str]:
        user = self._users.find_by_email(email)
        if user is None or not verify_password(password, user.password_hash):
            raise InvalidCredentialsError()
        token = issue_jwt(user.id)
        return UserDTO.model_validate(user), token

    def get_user(self, user_id: UUID) -> UserDTO:
        user = self._users.find_by_id(user_id)
        if user is None:
            raise UserNotFoundError(str(user_id))
        return UserDTO.model_validate(user)
