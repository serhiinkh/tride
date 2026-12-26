"""What a long chat still tells the model."""

from types import SimpleNamespace

from api.services import chat_service
from api.services.chat_service import _to_llm_messages


def _chat(turns: int) -> list:
    return [
        SimpleNamespace(role=role, content=f"{role} {n}", status=None, tool_events=None)
        for n in range(1, turns + 1)
        for role in ("user", "assistant")
    ]


def test_short_chat_is_sent_unchanged():
    messages = _to_llm_messages(_chat(5))

    assert [m.content for m in messages] == [m.content for m in _chat(5)]


def test_old_user_messages_stay_and_old_answers_are_left_out():
    messages = _to_llm_messages(_chat(8))

    assert len(messages) == 11
    assert messages[0].role == "user"
    assert messages[0].content.endswith("- user 1\n- user 2\n- user 3")
    assert "answers are left out" in messages[0].content
    assert "assistant 3" not in messages[0].content
    assert messages[1].content == "user 4"


def test_very_long_chat_keeps_the_first_and_newest_messages(monkeypatch):
    monkeypatch.setattr(chat_service, "_EARLIER_TOTAL_CHARS", 20)

    earlier = _to_llm_messages(_chat(12))[0].content

    assert earlier.endswith("- user 1\n(some messages left out)\n- user 6\n- user 7")


def test_one_huge_message_is_shortened():
    chat = _chat(7)
    chat[0].content = "x" * 50_000

    assert len(_to_llm_messages(chat)[0].content) < 2_000
