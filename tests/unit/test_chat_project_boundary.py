from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

import api.routers.projects.chats as chats_router
from api.auth.membership import MemberContext, Role
from api.services.chat_service import ChatNotFoundError, ChatService
from engine.dto import ChatDTO, UserDTO
from engine.models import Chat


def test_chat_service_requires_route_project_match() -> None:
    chat = _chat(project_id=uuid4(), user_id=uuid4())
    service = _service_for_chat(chat)

    with pytest.raises(ChatNotFoundError):
        service.get(
            project_id=uuid4(),
            chat_id=chat.id,
            requester_user_id=chat.user_id,
        )


def test_chat_service_allows_matching_project_and_owner() -> None:
    chat = _chat(project_id=uuid4(), user_id=uuid4())
    service = _service_for_chat(chat)

    dto = service.get(
        project_id=chat.project_id,
        chat_id=chat.id,
        requester_user_id=chat.user_id,
    )

    assert dto.id == chat.id
    assert dto.project_id == chat.project_id


def test_chat_router_passes_member_project_to_service() -> None:
    project_id = uuid4()
    chat_id = uuid4()
    service = FakeChatService(
        chat=_chat_dto(project_id=project_id, user_id=uuid4(), chat_id=chat_id)
    )
    ctx = _member(project_id, service.chat.user_id)

    response = chats_router.get_chat(chat_id=chat_id, ctx=ctx, svc=service)

    assert response.chat.id == chat_id
    assert service.get_with_messages_args == (project_id, chat_id, ctx.user.id)


def test_chat_router_maps_wrong_project_to_404() -> None:
    project_id = uuid4()
    chat_id = uuid4()
    service = FakeChatService(error=ChatNotFoundError("wrong project"))

    with pytest.raises(HTTPException) as exc:
        chats_router.get_chat(chat_id=chat_id, ctx=_member(project_id, uuid4()), svc=service)

    assert exc.value.status_code == 404


class FakeChatRepository:
    def __init__(self, chat: Chat | None) -> None:
        self.chat = chat

    def find_by_id(self, chat_id: UUID) -> Chat | None:
        if self.chat is None or self.chat.id != chat_id:
            return None
        return self.chat


class FakeSession:
    def commit(self) -> None:
        pass


class FakeChatService:
    def __init__(
        self,
        *,
        chat: ChatDTO | None = None,
        error: Exception | None = None,
    ) -> None:
        self.chat = chat
        self.error = error
        self.get_with_messages_args: tuple[UUID, UUID, UUID] | None = None

    def get_with_messages(
        self,
        *,
        project_id: UUID,
        chat_id: UUID,
        requester_user_id: UUID,
    ) -> tuple[ChatDTO, list]:
        self.get_with_messages_args = (project_id, chat_id, requester_user_id)
        if self.error:
            raise self.error
        assert self.chat is not None
        return self.chat, []


def _service_for_chat(chat: Chat) -> ChatService:
    service = ChatService.__new__(ChatService)
    service._session = FakeSession()
    service._chats = FakeChatRepository(chat)
    service._messages = None
    return service


def _chat(*, project_id: UUID, user_id: UUID) -> Chat:
    now = datetime(2026, 5, 17, tzinfo=timezone.utc)
    return Chat(
        id=uuid4(),
        project_id=project_id,
        user_id=user_id,
        title="Project chat",
        created_at=now,
        updated_at=now,
    )


def _chat_dto(*, project_id: UUID, user_id: UUID, chat_id: UUID) -> ChatDTO:
    now = datetime(2026, 5, 17, tzinfo=timezone.utc)
    return ChatDTO(
        id=chat_id,
        project_id=project_id,
        user_id=user_id,
        title="Project chat",
        created_at=now,
        updated_at=now,
    )


def _member(project_id: UUID, user_id: UUID) -> MemberContext:
    return MemberContext(
        user=UserDTO(
            id=user_id,
            email="member@example.com",
            name="Member",
            is_admin=False,
            created_at=datetime(2026, 5, 17, tzinfo=timezone.utc),
        ),
        project_id=project_id,
        role=Role.member,
    )
