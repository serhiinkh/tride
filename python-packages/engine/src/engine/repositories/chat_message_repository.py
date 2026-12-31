from collections.abc import Collection, Iterable
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from engine.chat_sources import without_sources
from engine.models import Chat, ChatMessage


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

    def list_with_sources(self, project_id: UUID) -> list[ChatMessage]:
        """Answers in all chats of a project that saved excerpts."""
        return list(
            self._s.scalars(
                select(ChatMessage)
                .join(Chat, Chat.id == ChatMessage.chat_id)
                .where(
                    Chat.project_id == project_id,
                    or_(ChatMessage.citations.is_not(None), ChatMessage.tool_events.is_not(None)),
                )
            )
        )

    def forget_sources(
        self, project_id: UUID, source_ids: Iterable[UUID], filenames: Collection[str] = ()
    ) -> None:
        """Take the saved excerpts of these files or tickets out of all chats."""
        gone = {str(source_id) for source_id in source_ids}
        if not gone:
            return
        for message in self.list_with_sources(project_id):
            citations, events = without_sources(
                message.citations, message.tool_events, gone, filenames
            )
            if citations != message.citations or events != message.tool_events:
                message.citations, message.tool_events = citations, events

    def find_by_id(self, message_id: UUID) -> ChatMessage | None:
        return self._s.get(ChatMessage, message_id)

    def lock(self, chat_id: UUID, message_id: UUID) -> ChatMessage | None:
        """Read the current row and hold it until commit."""
        return self._s.execute(
            select(ChatMessage)
            .where(ChatMessage.id == message_id, ChatMessage.chat_id == chat_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()

    def count_in_chat(self, chat_id: UUID) -> int:
        return self._s.execute(
            select(func.count()).select_from(ChatMessage).where(ChatMessage.chat_id == chat_id)
        ).scalar_one()

    def add(self, message: ChatMessage) -> None:
        self._s.add(message)

    def delete_from(self, chat_id: UUID, message_id: UUID) -> int:
        """Delete the message with `message_id` plus every message after it
        (by created_at, id tuple) within the chat. Returns the row count.

        Used by the edit-and-resend flow: the user edits a prior turn, so
        that turn AND everything generated in response to it are wiped
        before the new content streams. Caller commits."""
        anchor = self._s.get(ChatMessage, message_id)
        if anchor is None or anchor.chat_id != chat_id:
            return 0
        result = self._s.execute(
            delete(ChatMessage)
            .where(ChatMessage.chat_id == chat_id)
            .where(
                # >= (created_at, id) — same composite ordering used by list_by_chat
                (ChatMessage.created_at > anchor.created_at)
                | ((ChatMessage.created_at == anchor.created_at) & (ChatMessage.id >= anchor.id))
            )
        )
        return result.rowcount or 0
