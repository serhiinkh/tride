from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from engine.auth.activation import hash_activation_token
from engine.models import User


class UserRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_email(self, email: str) -> User | None:
        return self._s.execute(select(User).where(User.email == email)).scalar_one_or_none()

    def find_by_id(self, user_id: UUID) -> User | None:
        return self._s.get(User, user_id)

    def find_by_activation_token(self, token: str) -> User | None:
        """Look a pending user up by the raw token from the activation link.

        Matches the stored hash. Also matches the deprecated plaintext column so
        a token written by an older app version mid-deploy still works.
        """
        return self._s.execute(
            select(User).where(
                or_(
                    User.activation_token_hash == hash_activation_token(token),
                    User.activation_token == token,
                )
            )
        ).scalar_one_or_none()

    def count(self) -> int:
        return self._s.execute(select(func.count(User.id))).scalar_one()

    def add(self, user: User) -> None:
        self._s.add(user)
