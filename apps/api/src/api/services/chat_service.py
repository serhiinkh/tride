"""Chat lifecycle: create / list / get / delete / rename.

`send_message` owns the agent-backed chat retrieval flow; keep this module
focused on ownership + persistence around that flow.

Chats are **private to their creator** within a project. The router enforces
project membership; this service additionally enforces `chat.user_id ==
requester` and surfaces a single `ChatNotFoundError` for both "doesn't exist"
and "not yours" so we don't leak existence.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from engine.dto import ChatDTO, ChatMessageDTO, CitationDTO, ToolEventDTO
from engine.chat_sources import cited_file_ids, cited_ticket_ids, without_sources
from engine.models import Chat, ChatMessage
from engine.providers.cancellation import cancellation_scope
from api.agents.citation_check import check_citations
from api.agents.types import InterruptedAnswer
from api.repositories.chat_stop_repository import ChatStopRepository
from api.services.chat_cancellation import ChatCancellation
from api.services.file_service import FileService
from engine.providers.base import LlmMessage
from engine.providers.decisions import get_decision_provider
from engine.readers import all_files
from engine.repositories import (
    CardRepository,
    ChatMessageRepository,
    ChatRepository,
    FileRepository,
)
from engine.services import Actor

log = logging.getLogger(__name__)

_TITLE_MAX = 255

# Conversation context window: number of prior messages to include in the LLM
# prompt. Keeps token usage bounded for long chats.
_HISTORY_WINDOW = 10
# The user's own older messages stay, because they are short and can hold
# instructions for the whole chat.
_EARLIER_MESSAGE_CHARS = 1_000
_EARLIER_TOTAL_CHARS = 8_000
_HISTORY_PATCH_CHARS = 3_000
# Number of recent messages fed to the query rewriter so it can resolve
# follow-ups like "tell me more about that". Smaller than _HISTORY_WINDOW
# because the rewriter's prompt should stay tight.
_REWRITE_HISTORY_WINDOW = 4
# Soft cap on auto-generated chat titles derived from the first user message.
_TITLE_AUTOGEN_LEN = 50


class ChatNotFoundError(LookupError):
    """Raised when a chat doesn't exist OR the requester doesn't own it."""


class ChatDraftNotFoundError(LookupError):
    """Raised when the message has no prepared file with this id."""


class ChatTitleTooLongError(ValueError):
    """Raised when a rename / create exceeds the 255-char column limit."""


@dataclass
class StreamEvent:
    """One framed event emitted by `send_message_stream`. The router serialises
    these into SSE lines on the wire; the service stays transport-agnostic.

    Event variants:
      - "user":         persisted user-turn DTO (sent immediately so the
                        UI can render it before the agent starts)
      - "tool_call":    {id, name, arguments} — agent invoked a tool
      - "tool_result":  {id, name, summary}   — short synopsis of the result
      - "citations":    {citations} — cumulative live citation array
                                      (fired after each `search` call;
                                      lets the UI promote [N] markers
                                      to clickable badges as the answer
                                      streams instead of waiting for
                                      the terminal `assistant` event)
      - "thought":      {id, text}   — streamed reasoning chunk when
                                      thinking mode is on; client
                                      groups by id (one thought per
                                      planning round)
      - "token":        {text} — partial text of the final answer
      - "text_clear":   {}    — discard accumulated streamed text (rare;
                                fires when a no-search round is coached)
      - "assistant":    persisted assistant-turn DTO (sent on success)
      - "error":        {message} — terminal failure, no assistant turn
    """

    event: str
    data: dict[str, Any]


class ChatService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._chats = ChatRepository(session)
        self._messages = ChatMessageRepository(session)
        self._files = FileRepository(session)

    # --- CRUD ---

    def create(self, *, project_id: UUID, user_id: UUID, title: str | None = None) -> ChatDTO:
        chat = Chat(project_id=project_id, user_id=user_id)
        if title is not None:
            self._validate_title(title)
            chat.title = title
        self._chats.add(chat)
        self._session.commit()
        return ChatDTO.model_validate(chat)

    def list(self, *, project_id: UUID, user_id: UUID) -> list[ChatDTO]:
        return [ChatDTO.model_validate(c) for c in self._chats.list_for_user(project_id, user_id)]

    def get(self, *, project_id: UUID, chat_id: UUID, requester_user_id: UUID) -> ChatDTO:
        chat = self._load_owned(project_id, chat_id, requester_user_id)
        return ChatDTO.model_validate(chat)

    def get_with_messages(
        self, *, project_id: UUID, chat_id: UUID, requester_user_id: UUID
    ) -> tuple[ChatDTO, list[ChatMessageDTO]]:
        chat = self._load_owned(project_id, chat_id, requester_user_id)
        messages = self._messages.list_by_chat(chat_id)
        return (
            ChatDTO.model_validate(chat),
            [_message_to_dto(m) for m in self._readable(project_id, messages)],
        )

    def delete(self, *, project_id: UUID, chat_id: UUID, requester_user_id: UUID) -> None:
        chat = self._load_owned(project_id, chat_id, requester_user_id)
        self._chats.delete(chat)
        self._session.commit()

    def rename(
        self, *, project_id: UUID, chat_id: UUID, requester_user_id: UUID, title: str
    ) -> ChatDTO:
        self._validate_title(title)
        chat = self._load_owned(project_id, chat_id, requester_user_id)
        chat.title = title
        self._session.commit()
        return ChatDTO.model_validate(chat)

    def stop(
        self, *, project_id: UUID, chat_id: UUID, requester_user_id: UUID, request_id: UUID
    ) -> None:
        self._load_owned(project_id, chat_id, requester_user_id)
        ChatStopRepository(self._session).request(chat_id, request_id)
        self._session.commit()

    def check_citations(
        self, *, project_id: UUID, chat_id: UUID, requester_user_id: UUID, message_id: UUID
    ) -> ChatMessageDTO:
        """Check a saved answer's citations once and store the result with them. Returns
        the answer unchanged when it has nothing to check or no decision model is set up."""
        self._load_owned(project_id, chat_id, requester_user_id)
        history = self._messages.list_by_chat(chat_id)
        index = next((i for i, m in enumerate(history) if m.id == message_id), None)
        if index is None:
            raise ChatNotFoundError(str(message_id))
        message = _message_to_dto(self._readable(project_id, [history[index]])[0])
        question = history[index - 1].content if index else ""
        decider = get_decision_provider()
        if (
            decider is None
            or message.role != "assistant"
            or message.status != "completed"
            or not message.citations
            # Also true when a source is hidden from this person. The saved one must stay.
            or any(citation.checks is not None for citation in message.citations)
        ):
            return message

        # Give the database connection back while the model works.
        self._session.rollback()
        checked = check_citations(
            decider,
            project_id=project_id,
            question=question,
            answer=message.content,
            citations=message.citations,
        )
        row = self._messages.lock(chat_id, message_id)
        if row is None:  # replaced by an edited question meanwhile
            raise ChatNotFoundError(str(message_id))
        row.citations = [citation.model_dump(mode="json") for citation in checked]
        self._session.commit()
        return _message_to_dto(row)

    def create_drafted_file(
        self,
        *,
        project_id: UUID,
        chat_id: UUID,
        requester_user_id: UUID,
        message_id: UUID,
        event_id: str,
        filename: str,
        folder_id: UUID | None,
    ) -> ChatMessageDTO:
        """Create the file an answer prepared, once. The person confirmed this name
        and folder. The text comes from the saved answer, as it was shown."""
        self._load_owned(project_id, chat_id, requester_user_id)
        message = self._messages.lock(chat_id, message_id)
        # A copy, because changes inside a JSON column are not detected.
        events = copy.deepcopy(message.tool_events or []) if message is not None else []
        draft = next(
            (
                event["result"]["draft"]
                for event in events
                if event["id"] == event_id and (event.get("result") or {}).get("draft")
            ),
            None,
        )
        if draft is None:
            raise ChatDraftNotFoundError(event_id)
        if draft.get("created_file_id") is None:
            file_id = uuid4()
            files = FileService(self._session)
            # The answer keeps showing the name and folder the person chose.
            draft.update(
                created_file_id=str(file_id),
                filename=filename.strip(),
                folder_id=str(folder_id) if folder_id else None,
                folder_path=files.folder_display_path(project_id, folder_id),
            )
            message.tool_events = events
            # Commits the file and the message together.
            files.create_text_file(
                project_id=project_id,
                filename=filename,
                content=draft["content"],
                folder_id=folder_id,
                actor=Actor.web(requester_user_id),
                file_id=file_id,
            )
        return _message_to_dto(self._readable(project_id, [message])[0])

    # --- send message (agent-backed retrieval) ---

    def send_message(
        self,
        *,
        project_id: UUID,
        chat_id: UUID,
        requester_user_id: UUID,
        content: str,
        mode: str = "standard",
        request_id: UUID | None = None,
    ) -> tuple[ChatMessageDTO, ChatMessageDTO]:
        """Block-and-show variant of `send_message_stream`. Drains the
        agent's event stream into a single assistant message + citations
        + tool_events record, then commits and returns. Used by callers
        that don't want SSE (the legacy non-streaming endpoint, tests)."""
        events = self.send_message_stream(
            project_id=project_id,
            chat_id=chat_id,
            requester_user_id=requester_user_id,
            content=content,
            mode=mode,
            request_id=request_id,
        )
        user_dto: ChatMessageDTO | None = None
        assistant_dto: ChatMessageDTO | None = None
        error_message: str | None = None
        for ev in events:
            if ev.event == "user":
                user_dto = ChatMessageDTO.model_validate(ev.data)
            elif ev.event == "assistant":
                assistant_dto = ChatMessageDTO.model_validate(ev.data)
            elif ev.event == "error":
                error_message = ev.data.get("message", "agent error")
        if error_message is not None:
            raise RuntimeError(error_message)
        if user_dto is None or assistant_dto is None:
            raise RuntimeError("send_message: agent stream ended without final messages")
        return user_dto, assistant_dto

    def send_message_stream(
        self,
        *,
        project_id: UUID,
        chat_id: UUID,
        requester_user_id: UUID,
        content: str,
        mode: str = "standard",
        replace_from_message_id: UUID | None = None,
        request_id: UUID | None = None,
        cancellation: ChatCancellation | None = None,
    ) -> Iterator[StreamEvent]:
        """Streaming variant of `send_message`, driven by the chat agent. Yields:

        - one `user` event with the persisted user-turn DTO
        - zero or more `tool_call` / `tool_result` events as the agent
          decides what to fetch (search, list_folders, list_files, etc.)
        - zero or more `token` events as the final answer streams
        - exactly one terminal event: `assistant` (success) or `error` (failure)

        ``replace_from_message_id`` powers the edit-and-resend flow: when
        set, the message with that id AND every message after it are
        deleted before the new content is appended. Used when the user
        edits a prior user turn — the original turn + the assistant
        answer it produced are wiped, and the edited content runs as if
        for the first time.

        On success the assistant message + its tool_events + citations are
        committed to the DB. Disconnects leave generation running. An explicit
        stop closes the active stream cooperatively and persists partial content
        with status="stopped", using the same request replay rules.
        """
        chat = self._load_owned(project_id, chat_id, requester_user_id)

        # The same chat lock covers the original request and every retry. A retry
        # waits for an in-flight answer, then replays it without another model call.
        chat = self._chats.lock_for_send(chat.id)
        if chat is None or chat.project_id != project_id or chat.user_id != requester_user_id:
            raise ChatNotFoundError(str(chat_id))
        if request_id is not None:
            existing = self._messages.find_by_id(request_id)
            if existing is not None:
                if (
                    existing.chat_id != chat.id
                    or existing.role != "user"
                    or existing.content != content
                ):
                    yield StreamEvent("error", {"message": "This request ID is already in use."})
                    return
                history = self._messages.list_by_chat(chat.id)
                index = next(i for i, message in enumerate(history) if message.id == request_id)
                reply = history[index + 1] if index + 1 < len(history) else None
                if reply is None or reply.role != "assistant":
                    yield StreamEvent(
                        "error", {"message": "The saved answer could not be recovered."}
                    )
                    return
                yield StreamEvent("user", _message_dict(existing))
                shown = self._readable(project_id, [reply])[0]
                yield StreamEvent("assistant", _message_dict(shown))
                return

        # 0. Edit-and-resend: clear the message we're replacing + everything
        # that came after it. Done in the SAME transaction as the new
        # user-turn insert, so a mid-flight crash leaves no orphaned
        # half-truncated history.
        if replace_from_message_id is not None:
            anchor = self._messages.find_by_id(replace_from_message_id)
            if anchor is None or anchor.chat_id != chat.id:
                raise ChatNotFoundError(
                    f"replace_from_message_id {replace_from_message_id} not in chat"
                )
            if anchor.role != "user":
                # Editing an assistant turn doesn't make sense — the user
                # owns user turns; assistant turns are model output.
                raise ValueError("can only replace_from a user message")
            self._messages.delete_from(chat.id, replace_from_message_id)
            # No commit yet — the next `add` + `flush` carries it through.

        # 1. Persist user turn first; emit immediately so the UI can render it
        # while the agent works.
        user_message = ChatMessage(
            **({"id": request_id} if request_id is not None else {}),
            chat_id=chat.id,
            role="user",
            content=content,
            created_at=datetime.now(timezone.utc),
        )
        self._messages.add(user_message)
        self._session.flush()
        yield StreamEvent("user", _message_dict(user_message))

        # 2. Run the agent loop. Map AgentEvent → SSE StreamEvent. Import
        # is lazy because GraphChatAgent's transitive deps re-enter
        # `api.services` (via FileService / FolderService used in tools),
        # which would otherwise cycle through this module's import.
        from api.agents.graph.runner import GraphChatAgent

        history = self._messages.list_by_chat(chat.id)
        prior = self._readable(project_id, [m for m in history if m.id != user_message.id])
        agent = GraphChatAgent(
            project_id=chat.project_id,
            session=self._session,
            history_lines=_format_history_lines(prior),
            thinking=(mode == "thinking"),
            interrupted_answer=_interrupted_answer(prior),
            carried_citations=_carried_citations(prior),
            user_id=requester_user_id,
        )
        prior_llm = _to_llm_messages(prior)

        text_parts: list[str] = []
        citations_payload: list[dict[str, Any]] | None = None
        tool_events_payload: list[dict[str, Any]] | None = None
        full_text = ""
        errored = False
        stopped = False

        try:
            for event in _run_with_cancellation(agent, prior_llm, content, cancellation):
                if event.kind == "tool_call":
                    yield StreamEvent("tool_call", event.data)
                elif event.kind == "tool_result":
                    yield StreamEvent("tool_result", event.data)
                elif event.kind == "citations":
                    yield StreamEvent("citations", event.data)
                elif event.kind == "thought":
                    yield StreamEvent("thought", event.data)
                elif event.kind == "text_chunk":
                    text_parts.append(event.data["text"])
                    yield StreamEvent("token", {"text": event.data["text"]})
                elif event.kind == "text_clear":
                    # Discard streamed text from a coached round — the
                    # next iteration will re-stream the corrected answer.
                    text_parts.clear()
                    yield StreamEvent("text_clear", {})
                elif event.kind == "done":
                    stopped = event.data.get("stopped", False)
                    full_text = event.data["full_text"]
                    citations_payload = event.data["citations"] or None
                    tool_events_payload = event.data["tool_events"] or None
                elif event.kind == "error":
                    errored = True
                    self._session.rollback()
                    yield StreamEvent("error", event.data)
                    return
        except Exception as e:  # noqa: BLE001 -- defensive catch
            log.exception("agent run failed for chat=%s", chat.id)
            self._session.rollback()
            yield StreamEvent("error", {"message": str(e)})
            return

        if errored:
            return

        # 3. Persist assistant turn + bump updated_at + auto-title on first turn.
        # Use streamed text rather than full_text in case the agent ended
        # without yielding a `done` event (defensive — should not happen).
        assistant_text = full_text or "".join(text_parts)
        assistant_message = ChatMessage(
            chat_id=chat.id,
            role="assistant",
            content=assistant_text,
            status="stopped" if stopped else "completed",
            citations=citations_payload,
            tool_events=tool_events_payload,
            created_at=datetime.now(timezone.utc),
        )
        self._messages.add(assistant_message)
        self._chats.touch(chat)
        if chat.title == "New chat" and len(prior) == 0:
            chat.title = _autogen_title(content)
        self._session.commit()

        yield StreamEvent("assistant", _message_dict(assistant_message))

    # --- helpers ---

    def _load_owned(self, project_id: UUID, chat_id: UUID, requester_user_id: UUID) -> Chat:
        chat = self._chats.find_by_id(chat_id)
        if chat is None or chat.project_id != project_id or chat.user_id != requester_user_id:
            raise ChatNotFoundError(str(chat_id))
        return chat

    def _readable(self, project_id: UUID, messages: list[ChatMessage]) -> list[Any]:
        """The messages as the person may read them now. Answers stay as they were written, but
        the saved text of a file or ticket they can no longer open is left out. Files that were
        deleted keep their excerpts. A ticket that is gone may also be one that nobody may see."""
        hidden = self._hidden_files(project_id, messages) | self._hidden_tickets(
            project_id, messages
        )
        if not hidden:
            return messages
        shown = []
        for m in messages:
            citations, tool_events = without_sources(m.citations, m.tool_events, hidden)
            shown.append(
                SimpleNamespace(
                    id=m.id,
                    chat_id=m.chat_id,
                    role=m.role,
                    content=m.content,
                    status=m.status,
                    created_at=m.created_at,
                    citations=citations,
                    tool_events=tool_events,
                )
            )
        return shown

    def _hidden_files(self, project_id: UUID, messages: list[ChatMessage]) -> set[str]:
        cited = {
            UUID(file_id)
            for m in messages
            for file_id in cited_file_ids(m.citations, m.tool_events)
        }
        if not cited:
            return set()
        among = list(cited)
        with all_files(self._session):
            existing = self._files.visible_ids(project_id, among=among)
        return {
            str(file_id) for file_id in existing - self._files.visible_ids(project_id, among=among)
        }

    def _hidden_tickets(self, project_id: UUID, messages: list[ChatMessage]) -> set[str]:
        cited = {i for m in messages for i in cited_ticket_ids(m.citations, m.tool_events)}
        if not cited:
            return set()
        cards = CardRepository(self._session).list_by_ids(project_id, [UUID(i) for i in cited])
        return cited - {str(card.id) for card in cards}

    @staticmethod
    def _validate_title(title: str) -> None:
        if len(title) > _TITLE_MAX:
            raise ChatTitleTooLongError(f"title exceeds {_TITLE_MAX} chars")


def _to_llm_messages(prior: list[ChatMessage]) -> list[LlmMessage]:
    """Convert prior chat history (DB rows) into the LlmMessage form the
    agent's protocol expects. We carry the most recent `_HISTORY_WINDOW`
    messages in full, and only the user's side of everything older, so
    token use stays bounded for long chats. Tool-call detail from prior assistant turns is intentionally
    NOT replayed — the model has the *answer* already; rerunning the
    tools would just bloat the prompt."""
    recent = prior[-_HISTORY_WINDOW:]
    out: list[LlmMessage] = []
    if earlier := _earlier_user_messages(prior[:-_HISTORY_WINDOW]):
        out.append(LlmMessage(role="user", content=earlier))
    for m in recent:
        role = "user" if m.role == "user" else "assistant"
        out.append(LlmMessage(role=role, content=_history_content(m)))
    return out


def _earlier_user_messages(older: list[ChatMessage]) -> str:
    """The user's messages from before the history window, as one block.

    Past the size limit the first message and the newest ones stay.
    """
    texts = [
        text if len(text) <= _EARLIER_MESSAGE_CHARS else text[:_EARLIER_MESSAGE_CHARS] + "…"
        for m in older
        if m.role == "user" and (text := (m.content or "").strip())
    ]
    if not texts:
        return ""
    first, rest = texts[0], texts[1:]
    total = len(first)
    kept: list[str] = []
    for text in reversed(rest):
        total += len(text)
        if total > _EARLIER_TOTAL_CHARS:
            break
        kept.append(text)
    lines = [f"- {first}"]
    if len(kept) < len(rest):
        lines.append("(some messages left out)")
    lines.extend(f"- {text}" for text in reversed(kept))
    return (
        "[Earlier messages from the user in this chat, oldest first. They were already "
        "answered. The answers are left out here, so do not guess what they said. "
        "Instructions for the whole chat still apply unless changed later.]\n" + "\n".join(lines)
    )


def _format_history_lines(prior: list[ChatMessage]) -> list[str]:
    """Render the last few messages as `User: …` / `Assistant: …` lines
    for the smart_search rewriter. Trims content per line so a long
    prior answer doesn't blow the rewriter's prompt budget."""
    recent = prior[-_REWRITE_HISTORY_WINDOW:]
    out: list[str] = []
    for m in recent:
        speaker = "User" if m.role == "user" else "Assistant"
        # Single-line, capped: the rewriter just needs topic anchors.
        flat = " ".join(_history_content(m).split())
        if len(flat) > 240:
            flat = flat[:237] + "…"
        out.append(f"{speaker}: {flat}")
    return out


def _autogen_title(content: str) -> str:
    """First N chars of the user's first message, with ellipsis if truncated.
    Strip newlines so titles stay single-line in the sidebar."""
    flat = " ".join(content.split())
    if len(flat) <= _TITLE_AUTOGEN_LEN:
        return flat
    return flat[: _TITLE_AUTOGEN_LEN - 1].rstrip() + "…"


def _message_to_dto(message) -> ChatMessageDTO:
    """JSONB → DTO with nested CitationDTO + ToolEventDTO. Pydantic doesn't
    auto-coerce dicts inside JSONB columns into nested models, so do it
    explicitly."""
    citations = (
        [CitationDTO.model_validate(c) for c in message.citations] if message.citations else None
    )
    tool_events = (
        [ToolEventDTO.model_validate(e) for e in message.tool_events]
        if message.tool_events
        else None
    )
    return ChatMessageDTO(
        id=message.id,
        chat_id=message.chat_id,
        role=message.role,
        content=message.content,
        status=getattr(message, "status", None) or "completed",
        citations=citations,
        tool_events=tool_events,
        created_at=message.created_at,
    )


def _message_dict(message) -> dict[str, Any]:
    """JSON-ready dict matching `ChatMessageOut` so it can be dropped straight
    into an SSE `data:` payload. Same shape the block-and-show endpoint emits."""
    return _message_to_dto(message).model_dump(mode="json")


def _run_with_cancellation(agent, prior, content, cancellation):
    if cancellation is None:
        yield from agent.run(prior, content)
    else:
        with cancellation_scope(cancellation):
            yield from agent.run(prior, content)


def _history_content(message: ChatMessage) -> str:
    content = message.content or ""
    if message.role != "assistant":
        return content
    if getattr(message, "status", None) == "stopped":
        content = "[The user stopped this response. It is incomplete.]\n" + content
    # So "make it shorter" can refer to a change the last answer prepared.
    for event in getattr(message, "tool_events", None) or []:
        result = event.get("result") or {}
        proposal = result.get("proposal")
        if proposal:
            patch = proposal["patch"][:_HISTORY_PATCH_CHARS]
            content += (
                f"\n\n[Prepared a change to {proposal['filename']}. The user decides "
                f"whether to apply it, so read the file for its current text.]\n{patch}"
            )
        if draft := result.get("draft"):
            created = draft.get("created_file_id")
            state = (
                f"The user created it as file {created}. Read that file for its current text."
                if created
                else "The user has not created it."
            )
            content += (
                f"\n\n[Prepared a new file {draft['filename']}. {state}]\n"
                f"{draft['content'][:_HISTORY_PATCH_CHARS]}"
            )
        if shown := result.get("suggestions"):
            titles = "\n".join(f"- {s['filename']}: {s['title']}" for s in shown)
            content += (
                "\n\n[Showed these open suggested updates. Look them up again for their "
                f"current state.]\n{titles}"
            )
    return content


def _interrupted_answer(prior: list[ChatMessage]) -> InterruptedAnswer | None:
    """Only the immediately preceding stopped pair supplies reusable evidence.

    Snapshots were saved under this chat's ownership checks. Do not recover
    evidence by treating the previous answer's prose as source material.
    """
    if len(prior) < 2:
        return None
    question, answer = prior[-2:]
    if (
        question.role != "user"
        or answer.role != "assistant"
        or getattr(answer, "status", None) != "stopped"
        or not answer.citations
    ):
        return None
    return InterruptedAnswer(
        question=question.content,
        partial_answer=answer.content or "",
        citations=[CitationDTO.model_validate(c) for c in answer.citations],
    )


# Saved passages from recent answers that the next turn may reuse.
_CARRIED_ANSWERS = 2
_CARRIED_MAX_CHARS = 12_000


def _carried_citations(prior: list[ChatMessage]) -> list[CitationDTO]:
    """Saved sources of the last answers, for follow-ups without a search.

    The latest answer's passages come first in their saved order, so its
    `[N]` numbers stay valid in the next turn. Earlier answers add only
    passages not already present. Stops before the character cap, never
    mid-list, so numbering is never shifted. Snapshots were saved under
    this chat's ownership checks.
    """
    answers = [m for m in reversed(prior) if m.role == "assistant" and m.citations][
        :_CARRIED_ANSWERS
    ]
    carried: list[CitationDTO] = []
    seen: set[UUID] = set()
    total = 0
    for index, answer in enumerate(answers):
        for raw in answer.citations:
            # The checks belong to the earlier answer's claims.
            citation = CitationDTO.model_validate(raw).model_copy(update={"checks": None})
            if index > 0 and citation.chunk_id in seen:
                continue
            total += len(citation.content)
            if total > _CARRIED_MAX_CHARS:
                return carried
            carried.append(citation)
            seen.add(citation.chunk_id)
    return carried
