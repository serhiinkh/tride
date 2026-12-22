"""A retry reuses its user turn and never regenerates a saved answer."""

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy.dialects import postgresql

from api.agents.graph.runner import GraphChatAgent
from api.agents.types import AgentEvent
from api.services.chat_service import ChatNotFoundError, ChatService
from engine.models import Chat
from engine.repositories.chat_repository import ChatRepository


@pytest.fixture
def chat_service(monkeypatch):
    now = datetime.now(timezone.utc)
    chat = Chat(
        id=uuid4(),
        project_id=uuid4(),
        user_id=uuid4(),
        title="New chat",
        created_at=now,
        updated_at=now,
    )
    state = {
        "messages": [],
        "committed": [],
        "calls": [],
        "locked": False,
        "deletes": 0,
        "fail_next": False,
    }

    def add(message):
        if message.id is None:
            message.id = uuid4()
        state["messages"].append(message)

    def commit():
        state["committed"] = list(state["messages"])

    def lock(chat_id):
        state["locked"] = True
        return chat

    def find(message_id):
        assert state["locked"], "Replay lookup must happen after the transaction lock"
        return next((m for m in state["messages"] if m.id == message_id), None)

    def delete(chat_id, message_id):
        state["deletes"] += 1
        index = next(i for i, m in enumerate(state["messages"]) if m.id == message_id)
        state["messages"] = state["messages"][:index]

    service = ChatService.__new__(ChatService)
    service._session = SimpleNamespace(
        flush=lambda: None,
        commit=commit,
        rollback=lambda: state.update(messages=list(state["committed"])),
    )
    service._chats = SimpleNamespace(
        find_by_id=lambda _: chat, lock_for_send=lock, touch=lambda _: None
    )
    service._messages = SimpleNamespace(
        find_by_id=find,
        add=add,
        list_by_chat=lambda _: list(state["messages"]),
        delete_from=delete,
    )

    def run(agent, prior, question):
        state["calls"].append(question)
        if state["fail_next"]:
            state["fail_next"] = False
            yield AgentEvent("error", {"message": "Synthetic failure"})
        else:
            yield AgentEvent(
                "done", {"full_text": "Saved answer", "citations": [], "tool_events": []}
            )

    monkeypatch.setattr(GraphChatAgent, "run", run)
    args = dict(
        project_id=chat.project_id,
        chat_id=chat.id,
        requester_user_id=chat.user_id,
        content="Question",
        request_id=uuid4(),
        mode="thinking",
    )
    return service, state, args


def test_retry_replays_completed_pair_without_a_second_model_call(chat_service):
    service, state, args = chat_service
    first = list(service.send_message_stream(**args))
    retry = list(service.send_message_stream(**args))
    assert [event.event for event in retry] == ["user", "assistant"]
    assert retry == first
    assert retry[0].data["id"] == str(args["request_id"])
    assert len(state["messages"]) == 2
    assert state["calls"] == ["Question"]


def test_failed_attempt_rolls_back_and_retry_creates_only_one_pair(chat_service):
    service, state, args = chat_service
    state["fail_next"] = True
    first = list(service.send_message_stream(**args))
    assert first[-1].event == "error"
    assert state["messages"] == []
    retry = list(service.send_message_stream(**args))
    assert retry[0].data["id"] == first[0].data["id"]
    assert retry[-1].event == "assistant"
    assert len(state["messages"]) == 2


def test_edit_retry_replays_before_truncating_again(chat_service):
    service, state, args = chat_service
    first = list(service.send_message_stream(**args))
    args.update(request_id=uuid4(), replace_from_message_id=first[0].data["id"], content="Edited")
    args["replace_from_message_id"] = UUID(args["replace_from_message_id"])
    list(service.send_message_stream(**args))
    list(service.send_message_stream(**args))
    assert state["deletes"] == 1
    assert state["calls"] == ["Question", "Edited"]
    assert len(state["messages"]) == 2


@pytest.mark.parametrize("collision", ["content", "chat", "role"])
def test_request_collision_never_replays_other_content(chat_service, collision):
    service, state, args = chat_service
    list(service.send_message_stream(**args))
    if collision == "content":
        args["content"] = "Different question"
    elif collision == "chat":
        state["messages"][0].chat_id = uuid4()
    else:
        state["messages"][0].role = "assistant"
    events = list(service.send_message_stream(**args))
    assert [event.event for event in events] == ["error"]
    assert "Saved answer" not in str(events)
    assert len(state["calls"]) == 1


def test_ownership_checked_before_lock_or_replay(chat_service):
    service, state, args = chat_service
    args["project_id"] = uuid4()
    with pytest.raises(ChatNotFoundError):
        list(service.send_message_stream(**args))
    assert not state["locked"]


def test_repository_locks_chat_row_and_refreshes_cached_state():
    queries = []
    repo = ChatRepository(SimpleNamespace(scalar=lambda query: queries.append(query)))
    repo.lock_for_send(uuid4())
    assert "FOR NO KEY UPDATE" in str(queries[0].compile(dialect=postgresql.dialect()))
    assert queries[0].get_execution_options()["populate_existing"] is True


def test_failed_edit_restores_prior_history_before_retry(chat_service):
    service, state, args = chat_service
    original = list(service.send_message_stream(**args))
    original_ids = [message.id for message in state["messages"]]
    args.update(
        request_id=uuid4(),
        replace_from_message_id=UUID(original[0].data["id"]),
        content="Revised question",
    )
    state["fail_next"] = True
    failed = list(service.send_message_stream(**args))
    assert failed[-1].event == "error"
    assert [message.id for message in state["messages"]] == original_ids
    retry = list(service.send_message_stream(**args))
    assert retry[-1].event == "assistant"
    assert len(state["messages"]) == 2
    assert state["messages"][0].content == "Revised question"
