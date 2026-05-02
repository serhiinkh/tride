from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import ApiKey


class ApiKeyRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def list_by_prefix(self, prefix: str) -> list[ApiKey]:
        return list(
            self._s.execute(select(ApiKey).where(ApiKey.prefix == prefix)).scalars()
        )

    def list_by_workspace(self, workspace_id: UUID) -> list[ApiKey]:
        return list(
            self._s.execute(
                select(ApiKey)
                .where(ApiKey.workspace_id == workspace_id)
                .order_by(ApiKey.created_at)
            ).scalars()
        )

    def add(self, api_key: ApiKey) -> None:
        self._s.add(api_key)
