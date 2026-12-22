"""A throttled, shared stop check copied into LangGraph worker contexts."""

from threading import Lock
from time import monotonic
from uuid import UUID

from engine.db import get_sessionmaker
from api.repositories.chat_stop_repository import ChatStopRepository


class ChatCancellation:
    def __init__(self, chat_id: UUID, request_id: UUID):
        self.chat_id = chat_id
        self.request_id = request_id
        self._lock = Lock()
        self._next_check = 0.0
        self._stopped = False

    def __call__(self) -> bool:
        with self._lock:
            if not self._stopped and monotonic() >= self._next_check:
                with get_sessionmaker()() as session:
                    self._stopped = ChatStopRepository(session).requested(
                        self.chat_id, self.request_id
                    )
                self._next_check = monotonic() + 0.25
            return self._stopped
