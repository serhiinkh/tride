"""Stop flags are independent of the long-running message transaction."""

from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.models import ChatStopRequest


class ChatStopRepository:
    def __init__(self, session: Session):
        self.session = session

    def request(self, chat_id: UUID, request_id: UUID) -> None:
        self.session.execute(
            insert(ChatStopRequest)
            .values(chat_id=chat_id, request_id=request_id)
            .on_conflict_do_nothing()
        )

    def requested(self, chat_id: UUID, request_id: UUID) -> bool:
        return self.session.get(ChatStopRequest, (chat_id, request_id)) is not None
