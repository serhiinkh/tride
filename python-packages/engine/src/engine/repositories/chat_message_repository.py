from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.models import ChatMessage


class ChatMessageRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def list_by_chat(self, chat_id: UUID) -> list[ChatMessage]:
        return list(
            self._s.execute(
                select(ChatMessage)
                .where(ChatMessage.chat_id == chat_id)
                .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            ).scalars()
        )

    def count_in_chat(self, chat_id: UUID) -> int:
        return self._s.execute(
            select(func.count())
            .select_from(ChatMessage)
            .where(ChatMessage.chat_id == chat_id)
        ).scalar_one()

    def add(self, message: ChatMessage) -> None:
        self._s.add(message)
