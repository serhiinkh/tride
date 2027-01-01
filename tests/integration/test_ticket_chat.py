"""Jira tickets in Tride's own chat: what it finds, what it saves, and who sees that later. Jira and
the models are simulated."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from api.agents import ticket_tools
from api.agents.graph import orchestrator, synthesizer
from api.services import search_service
from engine.db import get_engine, get_sessionmaker
from engine.models import Card, CardReader, ChatMessage
from engine.providers.base import ToolCall, TurnToolCall
from engine.services import JiraSourceService
from tests.integration.test_jira_sources import world  # noqa: F401
from tests.integration.test_ticket_texts import comments, desk, doc, start  # noqa: F401


@pytest.fixture
def chat(desk, monkeypatch):  # noqa: F811
    # The route that streams opens a session of its own. Earlier tests used another database.
    for cached in (get_engine, get_sessionmaker):
        cached.cache_clear()
    state = SimpleNamespace(script=[], tools=[], prompts=[], answers=[])

    class Llm:
        def generate_with_tools_stream(self, system, messages, tools, **_):
            state.tools.append({tool.name for tool in tools})
            state.prompts += [str(m.content) for m in messages]
            for name, arguments in state.script.pop(0):
                yield TurnToolCall(call=ToolCall(id=uuid4().hex, name=name, arguments=arguments))

        def stream(self, system, user):
            state.answers.append(user)
            yield "It waits [1]."

    monkeypatch.setattr(orchestrator, "get_llm_provider", Llm)
    monkeypatch.setattr(orchestrator, "get_decision_provider", lambda: None)
    monkeypatch.setattr(synthesizer, "get_llm_provider", Llm)
    monkeypatch.setattr(synthesizer, "_use_direct_provider", lambda: True)
    monkeypatch.setattr(search_service.SearchService, "smart_search", lambda self, **_: [])
    monkeypatch.setattr(
        ticket_tools,
        "JiraSourceService",
        lambda session: JiraSourceService(session, provider=desk.world.provider),
    )

    def ask(person: str, *calls: tuple[str, dict], chat_id: str | None = None) -> dict:
        client = desk.world.client(person)
        chats = f"/v1/projects/{desk.world.project}/chats"
        chat_id = chat_id or client.post(chats, json={}).json()["id"]
        state.script[:] = [[call] for call in calls] + [[("answer", {})]]
        state.tools.clear(), state.prompts.clear(), state.answers.clear()
        reply = client.post(f"{chats}/{chat_id}/messages/stream", json={"content": "What is open?"})
        assert "event: assistant" in reply.text, reply.text
        return {"id": chat_id, "message": saved(person, chat_id)}

    def saved(person: str, chat_id: str) -> dict:
        url = f"/v1/projects/{desk.world.project}/chats/{chat_id}"
        return desk.world.client(person).get(url).json()["messages"][-1]

    state.ask, state.saved, state.desk = ask, saved, desk
    yield state
    get_engine().dispose()
    for cached in (get_engine, get_sessionmaker):
        cached.cache_clear()


def stored(chat, chat_id: str) -> str:
    with chat.desk.world.sessions() as session:
        rows = session.scalars(select(ChatMessage).where(ChatMessage.chat_id == chat_id))
        return json.dumps([[row.citations, row.tool_events] for row in rows])


def test_search_adds_tickets_that_the_person_sees(chat) -> None:
    jira = chat.desk.world.jira
    jira.add(1, "Checkout", description=doc("The voucher field is missing"))
    jira.add(2, "Salaries", sees=("ada",), description=doc("The voucher of the boss"))
    start(chat.desk, "ada", "ben")

    for tool in ("search", "search_tickets"):
        [ada, ben] = [chat.ask(p, (tool, {"query": "voucher"})) for p in ("ada", "ben")]
        assert "boss" not in json.dumps([chat.prompts, chat.answers, ben]), tool
        found = {c["filename"] for c in ada["message"]["citations"]}
        assert found == {"SHOP-1 Checkout", "SHOP-2 Salaries"}, tool
        [source] = ben["message"]["citations"]
        assert source["ticket_id"] and source["file_id"] is None
        assert source["content"].startswith("Status: To Do. ")
        assert re.search(r"SHOP-1 Checkout \(last changed \d{4}-\d\d-\d\d\)", chat.answers[0])
        [event] = ben["message"]["tool_events"]
        assert event["summary"].startswith("1 ")
        assert event["result"]["items"][0]["ticket_id"] == source["ticket_id"]

    # Cleo sees no tickets, so the tools are not there, also when the model invents a call.
    answer = chat.ask("cleo", ("search_tickets", {"query": "voucher"}), ("search", {"query": "x"}))
    assert not chat.tools[0] & {"search_tickets", "read_ticket"}
    assert answer["message"]["citations"] is None
    assert "SHOP" not in json.dumps([chat.prompts, answer])


def test_a_filter_for_documents_finds_no_tickets(chat) -> None:
    chat.desk.world.jira.add(1, "Checkout", description=doc("voucher"))
    start(chat.desk, "ada")
    answer = chat.ask("ada", ("search", {"query": "voucher", "date_from": "2026-01-01"}))
    assert answer["message"]["citations"] is None


def test_a_ticket_is_read_from_jira_as_it_is_now(chat) -> None:
    jira = chat.desk.world.jira
    jira.add(1, "Checkout", description=doc("word " * 700))
    start(chat.desk, "ada", "ben")
    done = {"name": "Done", "statusCategory": {"key": "done"}}
    jira.change(1, status=done, comment=comments("First", "We ship on Monday"))

    answer = chat.ask(
        "ada", ("search_tickets", {"query": "word"}), ("read_ticket", {"ticket": "SHOP-1"})
    )
    sources = answer["message"]["citations"]
    assert "Status: To Do" in sources[0]["content"]
    read = [s["content"] for s in sources if "Read from Jira on 20" in s["content"]]
    assert len(read) == 1 and "Status: Done. Task. Not assigned." in read[0]
    whole = "\n\n".join(s["content"] for s in sources[1:])
    # Long tickets come in parts, each short enough to be shown whole, the newest comment first.
    assert whole.index("We ship on Monday") < whole.index("First")
    assert all(s["content"] in chat.answers[0] for s in sources[1:])
    assert len({s["chunk_id"] for s in sources}) == len(sources) > 3

    jira.broken["ada"] = 500
    chat.ask("ada", ("read_ticket", {"ticket": "shop-1"}))
    assert "Jira could not be read now" in chat.prompts[-1]
    jira.broken.clear()
    # Jira took the access away after the last sync.
    jira.tickets["1"]["sees"] = {"ada"}
    refused = chat.ask("ben", ("read_ticket", {"ticket": "SHOP-1"}))
    assert refused["message"]["citations"] is None
    assert '{"error": "ticket not found"}' in chat.prompts[-1]


def test_a_saved_answer_hides_a_ticket_that_is_no_longer_shared(chat) -> None:
    jira = chat.desk.world.jira
    jira.add(1, "Checkout", description=doc("voucher"), comment=comments("Secret wombat"))
    jira.add(2, "Open", description=doc("open voucher"))
    start(chat.desk, "ada", "ben")
    answer = chat.ask(
        "ben", ("read_ticket", {"ticket": "SHOP-1"}), ("read_ticket", {"ticket": "SHOP-2"})
    )
    assert "Secret wombat" in json.dumps(answer)

    with chat.desk.world.sessions() as session:
        [card_id] = session.scalars(
            select(Card.id).where(
                Card.project_id == chat.desk.world.project, Card.title == "SHOP-1 Checkout"
            )
        )
        session.execute(
            update(CardReader)
            .where(
                CardReader.card_id == card_id, CardReader.user_id == chat.desk.world.people["ben"]
            )
            .values(checked_at=CardReader.checked_at - timedelta(days=8))
        )
        session.commit()
    message = chat.saved("ben", answer["id"])
    assert message["content"] == "It waits [1]."
    hidden, still = message["citations"]
    assert (hidden["filename"], hidden["content"]) == ("Source not available", "")
    assert "open voucher" in still["content"]
    text = json.dumps(message)
    assert not any(word in text for word in ("wombat", "Checkout", "SHOP-1"))
    # The next question must not carry it to the model either.
    chat.ask("ben", chat_id=answer["id"])
    assert "wombat" not in json.dumps([chat.prompts, chat.answers])


def test_a_removed_jira_project_leaves_no_text_in_chats(chat) -> None:
    chat.desk.world.jira.add(1, "Checkout", description=doc("voucher"))
    start(chat.desk, "ada")
    answer = chat.ask("ada", ("read_ticket", {"ticket": "SHOP-1"}))
    assert "voucher" in stored(chat, answer["id"])
    source = f"{chat.desk.world.url}/sources/{chat.desk.world.source_id()}"
    assert chat.desk.world.client("ada").delete(source).status_code == 204
    text = stored(chat, answer["id"])
    assert "voucher" not in text and "Checkout" not in text
    assert chat.saved("ada", answer["id"])["content"] == "It waits [1]."


def test_a_ticket_deleted_in_jira_leaves_the_chats_with_its_card(chat) -> None:
    shop = chat.desk.world
    shop.jira.add(1, "Checkout", description=doc("voucher"))
    start(chat.desk, "ada")
    answer = chat.ask("ada", ("read_ticket", {"ticket": "SHOP-1"}))
    del shop.jira.tickets["1"]
    with shop.sessions() as session:
        session.execute(
            update(CardReader).values(checked_at=CardReader.checked_at - timedelta(days=8))
        )
        session.commit()
    shop.sync()
    assert "voucher" not in stored(chat, answer["id"])
