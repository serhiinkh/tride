from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import UserIdentity


class UserIdentityRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find(self, *, issuer: str, subject: str) -> UserIdentity | None:
        return self._s.execute(
            select(UserIdentity).where(
                UserIdentity.issuer == issuer, UserIdentity.subject == subject
            )
        ).scalar_one_or_none()

    def find_for_user(self, *, user_id: UUID, provider: str) -> UserIdentity | None:
        return self._s.execute(
            select(UserIdentity).where(
                UserIdentity.user_id == user_id, UserIdentity.provider == provider
            )
        ).scalar_one_or_none()

    def add(self, identity: UserIdentity) -> None:
        self._s.add(identity)
