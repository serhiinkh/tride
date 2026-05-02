from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.models import User


class UserRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_email(self, email: str) -> User | None:
        return self._s.execute(
            select(User).where(User.email == email)
        ).scalar_one_or_none()

    def find_by_id(self, user_id: UUID) -> User | None:
        return self._s.get(User, user_id)

    def find_by_activation_token(self, token: str) -> User | None:
        return self._s.execute(
            select(User).where(User.activation_token == token)
        ).scalar_one_or_none()

    def count(self) -> int:
        return self._s.execute(select(func.count(User.id))).scalar_one()

    def add(self, user: User) -> None:
        self._s.add(user)
