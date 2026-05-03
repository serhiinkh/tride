"""Chat CRUD: create / list / get / delete / rename.

Send-message lives in the same router (Phase B); kept here so the chat
endpoints share one prefix and one membership dependency.

Chats are private to their creator within a project. Membership is enforced
at the router level; ownership is enforced inside `ChatService` and surfaces
as 404 (we don't leak existence)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth.membership import MemberContext, require_project_member
from api.dependencies import get_chat_service
from api.schemas import (
    ChatCreate,
    ChatMessageOut,
    ChatOut,
    ChatRename,
    ChatWithMessagesOut,
    CitationOut,
    MessagePairOut,
    SendMessageRequest,
)
from api.services import ChatNotFoundError, ChatService, ChatTitleTooLongError
from engine.dto import ChatDTO, ChatMessageDTO

router = APIRouter(
    prefix="/v1/projects/{project_id}/chats",
    tags=["chats"],
)


@router.get("", response_model=list[ChatOut])
def list_chats(
    project_id: UUID,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> list[ChatOut]:
    return [_chat_to_out(c) for c in svc.list(project_id=project_id, user_id=ctx.user.id)]


@router.post("", response_model=ChatOut, status_code=status.HTTP_201_CREATED)
def create_chat(
    project_id: UUID,
    body: ChatCreate,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> ChatOut:
    try:
        dto = svc.create(project_id=project_id, user_id=ctx.user.id, title=body.title)
    except ChatTitleTooLongError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _chat_to_out(dto)


@router.get("/{chat_id}", response_model=ChatWithMessagesOut)
def get_chat(
    project_id: UUID,  # noqa: ARG001 -- path param needed for membership dep
    chat_id: UUID,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> ChatWithMessagesOut:
    try:
        chat, messages = svc.get_with_messages(
            chat_id=chat_id, requester_user_id=ctx.user.id
        )
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat not found")
    return ChatWithMessagesOut(
        chat=_chat_to_out(chat),
        messages=[_message_to_out(m) for m in messages],
    )


@router.delete("/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chat(
    project_id: UUID,  # noqa: ARG001
    chat_id: UUID,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> None:
    try:
        svc.delete(chat_id=chat_id, requester_user_id=ctx.user.id)
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat not found")


@router.post("/{chat_id}/messages", response_model=MessagePairOut, status_code=status.HTTP_201_CREATED)
def send_message(
    project_id: UUID,  # noqa: ARG001
    chat_id: UUID,
    body: SendMessageRequest,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> MessagePairOut:
    try:
        user_msg, assistant_msg = svc.send_message(
            chat_id=chat_id, requester_user_id=ctx.user.id, content=body.content
        )
    except ChatNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat not found")
    return MessagePairOut(
        user=_message_to_out(user_msg),
        assistant=_message_to_out(assistant_msg),
    )


@router.patch("/{chat_id}", response_model=ChatOut)
def rename_chat(
    project_id: UUID,  # noqa: ARG001
    chat_id: UUID,
    body: ChatRename,
    ctx: MemberContext = Depends(require_project_member()),
    svc: ChatService = Depends(get_chat_service),
) -> ChatOut:
    try:
        dto = svc.rename(
            chat_id=chat_id, requester_user_id=ctx.user.id, title=body.title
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
        citations=(
            [CitationOut(**c.model_dump()) for c in dto.citations]
            if dto.citations
            else None
        ),
        created_at=dto.created_at,
    )
