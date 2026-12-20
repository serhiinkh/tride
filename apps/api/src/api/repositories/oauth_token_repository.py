from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.orm import Session

from engine.models import OAuthAccessToken, OAuthRefreshToken


class OAuthTokenRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def revoke_for_member(self, *, user_id: UUID, project_id: UUID) -> int:
        """Revoke every live MCP access and refresh token a user holds for one
        project, across all clients. Returns the number of tokens revoked."""
        now = datetime.now(timezone.utc)
        revoked = 0
        for table in (OAuthAccessToken, OAuthRefreshToken):
            result = self._s.execute(
                update(table)
                .where(
                    table.user_id == user_id,
                    table.project_id == project_id,
                    table.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            revoked += result.rowcount or 0
        return revoked
