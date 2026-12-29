"""Chat CRUD: create / list / get / delete / rename.

Send-message lives in the same router (Phase B); kept here so the chat
endpoints share one prefix and one membership dependency.

Chats are private to their creator within a project. Membership is enforced
at the router level; ownership is enforced inside `ChatService` and surfaces
as 404 (we don't leak existence)."""

from __future__ import annotations

import json
import queue
import threading
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from engine.db import get_sessionmaker

from api.auth.membership import MemberContext, require_project_member
from api.dependencies import get_chat_service
from api.schemas import (
    ChatCreate,
    ChatMessageOut,
    ChatOut,
    ChatRename,
    ChatWithMessagesOut,
    CitationOut,
    CreateDraftedFile,
    MessagePairOut,
    SendMessageRequest,
    ToolEventOut,
)
from api.services import (
    ChatDraftNotFoundError,
    ChatNotFoundError,
    ChatService,
    ChatTitleTooLongError,
    FileNameInvalidError,
    FileNameTakenError,
    FileTooLargeError,
)
from api.services.chat_service import StreamEvent
from api.services.chat_cancellation import ChatCancellation
from api.services.file_service import FolderNotFoundError
from engine.dto import ChatDTO, ChatMessageDTO
from engine.readers import Reader, read_as

router = APIRouter(
    prefix="/v1/projects/{project_id}/chats",
    tags=["chats"],
)


@router.get("", response_model=list[ChatOut])
def list_chats(
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> list[ChatOut]:
    return [_chat_to_out(c) for c in svc.list(project_id=ctx.project_id, user_id=ctx.user.id)]


@router.post("", response_model=ChatOut, status_code=status.HTTP_201_CREATED)
def create_chat(
    body: ChatCreate,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> ChatOut:
    try:
        dto = svc.create(project_id=ctx.project_id, user_id=ctx.user.id, title=body.title)
    except ChatTitleTooLongError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _chat_to_out(dto)


@router.get("/{chat_id}", response_model=ChatWithMessagesOut)
def get_chat(
    chat_id: UUID,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> ChatWithMessagesOut:
    try:
        chat, messages = svc.get_with_messages(
            project_id=ctx.project_id,
            chat_id=chat_id,
            requester_user_id=ctx.user.id,
        )
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat not found")
    return ChatWithMessagesOut(
        chat=_chat_to_out(chat),
        messages=[_message_to_out(m) for m in messages],
    )


@router.delete("/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chat(
    chat_id: UUID,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> None:
    try:
        svc.delete(project_id=ctx.project_id, chat_id=chat_id, requester_user_id=ctx.user.id)
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat not found")


@router.post(
    "/{chat_id}/messages", response_model=MessagePairOut, status_code=status.HTTP_201_CREATED
)
def send_message(
    chat_id: UUID,
    body: SendMessageRequest,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> MessagePairOut:
    try:
        user_msg, assistant_msg = svc.send_message(
            project_id=ctx.project_id,
            chat_id=chat_id,
            requester_user_id=ctx.user.id,
            content=body.content,
            mode=body.mode,
            request_id=body.request_id,
        )
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat not found")
    return MessagePairOut(
        user=_message_to_out(user_msg),
        assistant=_message_to_out(assistant_msg),
    )


@router.post("/{chat_id}/messages/stream")
def send_message_stream(
    chat_id: UUID,
    body: SendMessageRequest,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
):
    """SSE variant of `POST /messages`. Emits `event: user`, then a stream of
    `event: token`, then a terminal `event: assistant` (success) or
    `event: error` (failure).

    Disconnects leave generation running so the answer survives navigation.
    An explicit POST to /requests/{request_id}/stop instead asks the producer
    to unwind cooperatively and save a stopped partial answer. The producer
    owns its DB session independently of the response connection.
    """

    # Validate ownership before opening the stream so a 404 stays a proper 404
    # response — once we return StreamingResponse, the status code is locked.
    try:
        svc.get(project_id=ctx.project_id, chat_id=chat_id, requester_user_id=ctx.user.id)
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat not found")

    # Hand-off queue between the producer thread and the SSE generator.
    # Producer keeps draining the LLM even if the consumer (the client
    # connection) goes away.
    events: "queue.Queue[object]" = queue.Queue()
    SENTINEL = object()

    def producer():
        try:
            with get_sessionmaker()() as session:
                read_as(session, Reader(ctx.user.id, ctx.project_id))
                worker_svc = ChatService(session)
                for ev in worker_svc.send_message_stream(
                    project_id=ctx.project_id,
                    chat_id=chat_id,
                    requester_user_id=ctx.user.id,
                    content=body.content,
                    mode=body.mode,
                    request_id=body.request_id,
                    replace_from_message_id=body.replace_from_message_id,
                    cancellation=ChatCancellation(chat_id, body.request_id)
                    if body.request_id
                    else None,
                ):
                    events.put(ev)
        except Exception:  # noqa: BLE001 -- never expose raw producer errors
            events.put(
                StreamEvent("error", {"message": "Couldn't complete the answer. Please try again."})
            )
        finally:
            events.put(SENTINEL)

    threading.Thread(target=producer, daemon=True).start()

    def event_stream():
        while True:
            ev = events.get()
            if ev is SENTINEL:
                break
            yield f"event: {ev.event}\ndata: {json.dumps(ev.data)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        # Defeat proxy buffering (nginx etc.) so tokens reach the browser as
        # they arrive rather than getting batched.
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@router.post("/{chat_id}/requests/{request_id}/stop", status_code=status.HTTP_204_NO_CONTENT)
def stop_generation(
    chat_id: UUID,
    request_id: UUID,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> None:
    try:
        svc.stop(
            project_id=ctx.project_id,
            chat_id=chat_id,
            requester_user_id=ctx.user.id,
            request_id=request_id,
        )
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat not found")


@router.post("/{chat_id}/messages/{message_id}/citation-checks", response_model=ChatMessageOut)
def check_citations(
    chat_id: UUID,
    message_id: UUID,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> ChatMessageOut:
    """Check whether the cited passages support the answer. The web app asks for this
    after an answer is shown. Repeating the request returns the saved result."""
    try:
        message = svc.check_citations(
            project_id=ctx.project_id,
            chat_id=chat_id,
            requester_user_id=ctx.user.id,
            message_id=message_id,
        )
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "answer not found")
    return _message_to_out(message)


@router.post(
    "/{chat_id}/messages/{message_id}/drafts/{event_id}",
    response_model=ChatMessageOut,
    status_code=status.HTTP_201_CREATED,
)
def create_drafted_file(
    chat_id: UUID,
    message_id: UUID,
    event_id: str,
    body: CreateDraftedFile,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> ChatMessageOut:
    """Create the new file an answer prepared. `event_id` is the tool event that holds
    the draft. Repeating the request returns the message without a second file."""
    try:
        message = svc.create_drafted_file(
            project_id=ctx.project_id,
            chat_id=chat_id,
            requester_user_id=ctx.user.id,
            message_id=message_id,
            event_id=event_id,
            filename=body.filename,
            folder_id=body.folder_id,
        )
    except (ChatNotFoundError, ChatDraftNotFoundError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "prepared file not found")
    except FolderNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "folder not found")
    except FileNameTakenError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    except FileNameInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    except FileTooLargeError as e:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(e))
    return _message_to_out(message)


@router.patch("/{chat_id}", response_model=ChatOut)
def rename_chat(
    chat_id: UUID,
    body: ChatRename,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> ChatOut:
    try:
        dto = svc.rename(
            project_id=ctx.project_id,
            chat_id=chat_id,
            requester_user_id=ctx.user.id,
            title=body.title,
        )
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat not found")
    except ChatTitleTooLongError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _chat_to_out(dto)


def _chat_to_out(dto: ChatDTO) -> ChatOut:
    return ChatOut(
        id=dto.id,
        project_id=dto.project_id,
        user_id=dto.user_id,
        title=dto.title,
        created_at=dto.created_at,
        updated_at=dto.updated_at,
    )


def _message_to_out(dto: ChatMessageDTO) -> ChatMessageOut:
    return ChatMessageOut(
        id=dto.id,
        chat_id=dto.chat_id,
        role=dto.role,
        content=dto.content,
        status=dto.status,
        citations=(
            [CitationOut(**c.model_dump()) for c in dto.citations] if dto.citations else None
        ),
        tool_events=(
            [ToolEventOut(**e.model_dump()) for e in dto.tool_events] if dto.tool_events else None
        ),
        created_at=dto.created_at,
    )
