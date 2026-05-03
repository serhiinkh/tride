"""Chat lifecycle: create / list / get / delete / rename.

`send_message` (the RAG glue) is added in Phase B; keep this module focused on
ownership + persistence for now.

Chats are **private to their creator** within a project. The router enforces
project membership; this service additionally enforces `chat.user_id ==
requester` and surfaces a single `ChatNotFoundError` for both "doesn't exist"
and "not yours" so we don't leak existence.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.vectors import Hit
from engine.dto import ChatDTO, ChatMessageDTO, CitationDTO
from engine.models import Chat, ChatMessage
from engine.providers import get_llm_provider
from engine.repositories import ChatMessageRepository, ChatRepository, FileRepository

log = logging.getLogger(__name__)

_TITLE_MAX = 255

# Conversation context window: number of prior messages to include in the LLM
# prompt. Keeps token usage bounded for long chats.
_HISTORY_WINDOW = 10
# Number of source chunks to retrieve per question.
_TOP_K = 5
# Soft cap on auto-generated chat titles derived from the first user message.
_TITLE_AUTOGEN_LEN = 50

_SYSTEM_PROMPT = (
    "You are a helpful assistant continuing a conversation about a specific "
    "project's documents. Earlier turns are provided for context. "
    "Answer the latest question using ONLY the numbered context blocks below. "
    "Cite sources inline using bracketed numbers like [1], [2] that match "
    "the numbered context blocks. If the context does not contain the answer, "
    "say so plainly."
)


class ChatNotFoundError(LookupError):
    """Raised when a chat doesn't exist OR the requester doesn't own it."""


class ChatTitleTooLongError(ValueError):
    """Raised when a rename / create exceeds the 255-char column limit."""


@dataclass
class StreamEvent:
    """One framed event emitted by `send_message_stream`. The router serialises
    these into SSE lines on the wire; the service stays transport-agnostic."""

    event: str  # "user" | "token" | "assistant" | "error"
    data: dict[str, Any]


class ChatService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._chats = ChatRepository(session)
        self._messages = ChatMessageRepository(session)
        self._files = FileRepository(session)

    # --- CRUD ---

    def create(
        self, *, project_id: UUID, user_id: UUID, title: str | None = None
    ) -> ChatDTO:
        chat = Chat(project_id=project_id, user_id=user_id)
        if title is not None:
            self._validate_title(title)
            chat.title = title
        self._chats.add(chat)
        self._session.commit()
        return ChatDTO.model_validate(chat)

    def list(self, *, project_id: UUID, user_id: UUID) -> list[ChatDTO]:
        return [
            ChatDTO.model_validate(c)
            for c in self._chats.list_for_user(project_id, user_id)
        ]

    def get(self, *, chat_id: UUID, requester_user_id: UUID) -> ChatDTO:
        chat = self._load_owned(chat_id, requester_user_id)
        return ChatDTO.model_validate(chat)

    def get_with_messages(
        self, *, chat_id: UUID, requester_user_id: UUID
    ) -> tuple[ChatDTO, list[ChatMessageDTO]]:
        chat = self._load_owned(chat_id, requester_user_id)
        messages = self._messages.list_by_chat(chat_id)
        return (
            ChatDTO.model_validate(chat),
            [_message_to_dto(m) for m in messages],
        )

    def delete(self, *, chat_id: UUID, requester_user_id: UUID) -> None:
        chat = self._load_owned(chat_id, requester_user_id)
        self._chats.delete(chat)
        self._session.commit()

    def rename(
        self, *, chat_id: UUID, requester_user_id: UUID, title: str
    ) -> ChatDTO:
        self._validate_title(title)
        chat = self._load_owned(chat_id, requester_user_id)
        chat.title = title
        self._session.commit()
        return ChatDTO.model_validate(chat)

    # --- send message (RAG glue) ---

    def send_message(
        self, *, chat_id: UUID, requester_user_id: UUID, content: str
    ) -> tuple[ChatMessageDTO, ChatMessageDTO]:
        """Persist a user turn, run hybrid retrieval, call the LLM, persist
        the assistant turn with citations. Returns (user_message, assistant_message).

        Reuses `SearchService.search()` for retrieval and the shared LLM
        provider; the prompt is custom because we need conversation history
        plus the retrieved context.

        Imports `SearchService` lazily to avoid pulling LLM/embedding clients
        into every CRUD code path.
        """
        from api.services.search_service import SearchService

        chat = self._load_owned(chat_id, requester_user_id)

        # 1. Persist the user message first so it's visible even if the LLM call fails.
        # Stamp created_at in Python instead of relying on Postgres `now()`,
        # which returns transaction-start time and would tie the two messages
        # for identical timestamps → unstable sort order.
        user_message = ChatMessage(
            chat_id=chat.id,
            role="user",
            content=content,
            created_at=datetime.now(timezone.utc),
        )
        self._messages.add(user_message)
        # Flush to populate ids, but don't commit until the assistant message
        # is also ready (or has failed).
        self._session.flush()

        # Snapshot history *before* this user turn, since we just added it
        # and want it to be the "current question," not part of context.
        history = self._messages.list_by_chat(chat.id)
        prior = [m for m in history if m.id != user_message.id]

        # 2. Retrieve relevant chunks for this question.
        search_svc = SearchService(self._session)
        hits = search_svc.search(
            project_id=chat.project_id, query=content, top_k=_TOP_K
        )

        # 3. Build prompt and call LLM. Don't reuse SearchService.summarize
        # because we need conversation history + a different system prompt.
        user_prompt = _build_user_prompt(prior, content, hits)
        try:
            answer = get_llm_provider().generate(_SYSTEM_PROMPT, user_prompt)
        except Exception:
            # Roll back the user message too — we don't want a hanging turn
            # the user can't get a response to. They can retry.
            self._session.rollback()
            raise

        # 4. Build citations (denormalize filename so reads don't need a join).
        citations = self._build_citations(hits)

        # 5. Persist assistant message. Same timestamp-in-Python trick as above
        # so it sorts strictly after the user message even within one tx.
        assistant_message = ChatMessage(
            chat_id=chat.id,
            role="assistant",
            content=answer,
            citations=[c.model_dump(mode="json") for c in citations] or None,
            created_at=datetime.now(timezone.utc),
        )
        self._messages.add(assistant_message)

        # 6. Bump updated_at + auto-title on first turn.
        self._chats.touch(chat)
        if chat.title == "New chat" and len(prior) == 0:
            chat.title = _autogen_title(content)

        self._session.commit()

        return _message_to_dto(user_message), _message_to_dto(assistant_message)

    def send_message_stream(
        self, *, chat_id: UUID, requester_user_id: UUID, content: str
    ) -> Iterator[StreamEvent]:
        """Streaming variant of `send_message`. Yields:

        - one `user` event with the persisted user-turn DTO
        - zero or more `token` events with the LLM's text chunks
        - exactly one terminal event: `assistant` (success) or `error` (failure)

        On success the assistant message is committed to the DB. The generator
        is designed to keep running even if the HTTP client disconnects mid-
        stream — FastAPI's StreamingResponse drains the generator, so the user
        always gets their answer persisted (matches ChatGPT's behavior).
        """
        from api.services.search_service import SearchService

        chat = self._load_owned(chat_id, requester_user_id)

        # 1. Persist user turn first; emit immediately so the UI can render it
        # while the LLM works.
        user_message = ChatMessage(
            chat_id=chat.id,
            role="user",
            content=content,
            created_at=datetime.now(timezone.utc),
        )
        self._messages.add(user_message)
        self._session.flush()
        yield StreamEvent("user", _message_dict(user_message))

        # 2. Snapshot prior history (excluding the just-added user message),
        # retrieve context, build the prompt.
        history = self._messages.list_by_chat(chat.id)
        prior = [m for m in history if m.id != user_message.id]
        hits = SearchService(self._session).search(
            project_id=chat.project_id, query=content, top_k=_TOP_K
        )
        user_prompt = _build_user_prompt(prior, content, hits)

        # 3. Stream LLM tokens. Catch broadly because Gemini errors come in
        # several shapes; we surface a single `event: error` and roll back the
        # uncommitted user-message flush.
        text_parts: list[str] = []
        try:
            for token in get_llm_provider().stream(_SYSTEM_PROMPT, user_prompt):
                text_parts.append(token)
                yield StreamEvent("token", {"text": token})
        except Exception as e:  # noqa: BLE001 -- intentional broad catch
            log.exception("LLM stream failed for chat=%s", chat.id)
            self._session.rollback()
            yield StreamEvent("error", {"message": str(e)})
            return

        # 4. Persist assistant turn + bump updated_at + auto-title on first turn.
        citations = self._build_citations(hits)
        assistant_message = ChatMessage(
            chat_id=chat.id,
            role="assistant",
            content="".join(text_parts),
            citations=[c.model_dump(mode="json") for c in citations] or None,
            created_at=datetime.now(timezone.utc),
        )
        self._messages.add(assistant_message)
        self._chats.touch(chat)
        if chat.title == "New chat" and len(prior) == 0:
            chat.title = _autogen_title(content)
        self._session.commit()

        yield StreamEvent("assistant", _message_dict(assistant_message))

    # --- helpers ---

    def _load_owned(self, chat_id: UUID, requester_user_id: UUID) -> Chat:
        chat = self._chats.find_by_id(chat_id)
        if chat is None or chat.user_id != requester_user_id:
            raise ChatNotFoundError(str(chat_id))
        return chat

    @staticmethod
    def _validate_title(title: str) -> None:
        if len(title) > _TITLE_MAX:
            raise ChatTitleTooLongError(f"title exceeds {_TITLE_MAX} chars")

    def _build_citations(self, hits: list[Hit]) -> list[CitationDTO]:
        if not hits:
            return []
        files = {f.id: f for f in self._files.find_many_by_ids([h.file_id for h in hits])}
        return [
            CitationDTO(
                chunk_id=h.chunk_id,
                file_id=h.file_id,
                store_file_id=h.store_file_id,
                filename=files[h.file_id].filename if h.file_id in files else "(deleted)",
                page_no=h.page_no,
                content=h.content,
                score=h.score,
            )
            for h in hits
        ]


def _build_user_prompt(prior: list[ChatMessage], question: str, hits: list[Hit]) -> str:
    """Format conversation history + retrieved context + current question into
    a single user prompt. The LLM provider takes (system, user) strings; we
    don't have a multi-message API surface yet, so we pack everything here."""
    parts: list[str] = []
    recent = prior[-_HISTORY_WINDOW:]
    if recent:
        parts.append("Conversation so far:")
        for m in recent:
            speaker = "User" if m.role == "user" else "Assistant"
            parts.append(f"{speaker}: {m.content}")
        parts.append("")

    if hits:
        parts.append("Context:")
        for i, hit in enumerate(hits, start=1):
            parts.append(f"[{i}] {hit.content}")
        parts.append("")
    else:
        parts.append("Context: (no relevant project documents were found)\n")

    parts.append(f"Question: {question}")
    return "\n".join(parts)


def _autogen_title(content: str) -> str:
    """First N chars of the user's first message, with ellipsis if truncated.
    Strip newlines so titles stay single-line in the sidebar."""
    flat = " ".join(content.split())
    if len(flat) <= _TITLE_AUTOGEN_LEN:
        return flat
    return flat[: _TITLE_AUTOGEN_LEN - 1].rstrip() + "…"


def _message_to_dto(message) -> ChatMessageDTO:
    """JSONB → CitationDTO list. Pydantic doesn't auto-coerce dicts in JSONB
    columns into nested DTOs, so do it explicitly."""
    citations = (
        [CitationDTO.model_validate(c) for c in message.citations]
        if message.citations
        else None
    )
    return ChatMessageDTO(
        id=message.id,
        chat_id=message.chat_id,
        role=message.role,
        content=message.content,
        citations=citations,
        created_at=message.created_at,
    )


def _message_dict(message) -> dict[str, Any]:
    """JSON-ready dict matching `ChatMessageOut` so it can be dropped straight
    into an SSE `data:` payload. Same shape the block-and-show endpoint emits."""
    return _message_to_dto(message).model_dump(mode="json")
