from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.models import ConnectedAccount


class ConnectedAccountRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find(self, user_id: UUID, provider: str, *, lock: bool = False) -> ConnectedAccount | None:
        statement = select(ConnectedAccount).where(
            ConnectedAccount.user_id == user_id, ConnectedAccount.provider == provider
        )
        if lock:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        return self._s.scalar(statement)

    def add(self, account: ConnectedAccount) -> None:
        self._s.add(account)

    def delete(self, account: ConnectedAccount) -> None:
        self._s.delete(account)

    def count(self, provider: str, client_id: str) -> int:
        """Accounts that work with this client of the app."""
        return (
            self._s.scalar(
                select(func.count())
                .select_from(ConnectedAccount)
                .where(
                    ConnectedAccount.provider == provider, ConnectedAccount.client_id == client_id
                )
            )
            or 0
        )
