from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import Chat


class ChatRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_id(self, chat_id: UUID) -> Chat | None:
        return self._s.get(Chat, chat_id)

    def lock_for_send(self, chat_id: UUID) -> Chat | None:
        """Serialize sends with NO KEY UPDATE, allowing stop rows to reference the chat."""
        return self._s.scalar(
            select(Chat)
            .where(Chat.id == chat_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )

    def list_for_user(self, project_id: UUID, user_id: UUID) -> list[Chat]:
        return list(
            self._s.execute(
                select(Chat)
                .where(Chat.project_id == project_id, Chat.user_id == user_id)
                .order_by(Chat.updated_at.desc())
            ).scalars()
        )

    def add(self, chat: Chat) -> None:
        self._s.add(chat)

    def delete(self, chat: Chat) -> None:
        self._s.delete(chat)

    def touch(self, chat: Chat) -> None:
        """Bump updated_at so the sidebar reorders. Set explicitly rather than
        relying on `onupdate` because the latter only fires when other columns
        change too."""
        chat.updated_at = datetime.now(timezone.utc)
