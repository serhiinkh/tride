"""Ticket text: search for agents, summaries, and who gets to see them. Jira and
the models are simulated."""

from __future__ import annotations

import asyncio
import zlib
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from api import mcp_server
from api.services import search_service
from engine.models import Card, CardReader, Chunk, Job, TicketChunk, TicketText
from engine.repositories import EmbeddingStateRepository
from engine.services import JiraSourceService, TicketTextService, ticket_text_service
from engine.services.ticket_text_service import split_ticket
from tests.integration.test_jira_sources import world  # noqa: F401

LONG = "The basket fails. " * 90


def doc(words: str) -> dict:
    return {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": words}]}],
    }


def comments(*texts: str) -> dict:
    rows = [
        {"id": str(n), "author": {"displayName": "Ada"}, "body": doc(t)}
        for n, t in enumerate(texts)
    ]
    return {"comments": rows, "total": len(rows)}


class Models:
    """Texts with the same words get close vectors."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.embedded: list[str] = []
        self.prompts: list[str] = []
        self.answer = "Refunds fail.\n\n- **Decided:** Wait for zebra."
        self.broken = False

    def embed(self, texts):
        self.embedded += texts
        return [self._vector(text) for text in texts]

    def _vector(self, text):
        vector = [0.001] * self.size
        for word in text.lower().split():
            vector[zlib.crc32(word.encode()) % self.size] += 1
        return vector

    def generate(self, system, prompt):
        self.prompts.append(prompt)
        if self.broken:
            raise RuntimeError("model is down")
        return self.answer


@pytest.fixture
def desk(world, monkeypatch):  # noqa: F811
    with world.sessions() as session:
        models = Models(EmbeddingStateRepository(session).vector_size())
    monkeypatch.setattr(search_service, "get_embedding_provider", lambda vectors: models)
    monkeypatch.setattr(search_service, "get_llm_provider", lambda: models)
    monkeypatch.setattr(mcp_server, "get_sessionmaker", lambda: world.sessions)
    monkeypatch.setattr(
        mcp_server,
        "JiraSourceService",
        lambda session: JiraSourceService(session, provider=world.provider),
    )
    # The search in files has tests of its own, and this project has no store.
    monkeypatch.setattr(search_service.SearchService, "search", lambda self, **_: [])
    server = mcp_server.create_mcp_app
    holder = {}
    real = mcp_server.MCPServer

    def keep(*args, **kwargs):
        holder["mcp"] = real(*args, **kwargs)
        return holder["mcp"]

    monkeypatch.setattr(mcp_server, "MCPServer", keep)
    server()

    def ask(person: str, tool: str, **arguments) -> str:
        token = SimpleNamespace(
            user_id=world.people[person], project_id=world.project, client_id="c", scopes=[]
        )
        monkeypatch.setattr(mcp_server, "get_access_token", lambda: token)
        try:
            result = asyncio.run(holder["mcp"].call_tool(tool, arguments))
        except Exception as error:  # noqa: BLE001
            assert type(error).__name__ == "ToolError", repr(error)
            return f"ERROR {error}"
        return result.content[0].text

    def prepare() -> None:
        with world.sessions() as session:
            TicketTextService(
                session, provider=world.provider, embedding=models, llm=models
            ).prepare(world.source_id())

    def texts() -> dict[str, TicketText]:
        with world.sessions() as session:
            rows = session.execute(
                select(Card.title, TicketText)
                .join(TicketText, TicketText.card_id == Card.id)
                .where(Card.project_id == world.project)
            )
            return {title.split()[0]: text for title, text in rows}

    return SimpleNamespace(world=world, models=models, ask=ask, prepare=prepare, texts=texts)


def start(desk, *people: str) -> None:
    for person in people:
        desk.world.connect(person)
    desk.world.add(people[0])
    desk.world.sync()
    desk.prepare()


def test_agents_find_only_tickets_that_their_person_sees(desk) -> None:
    desk.world.jira.add(1, "Checkout", description=doc("The voucher field is missing"))
    desk.world.jira.add(2, "Salaries", sees=("ada",), description=doc("The voucher of the boss"))
    start(desk, "ada", "ben")

    for tool in ("search", "search_tickets"):
        ada, ben = (desk.ask(p, tool, query="voucher") for p in ("ada", "ben"))
        assert "SHOP-1" in ada and "SHOP-2" in ada, tool
        assert "SHOP-1" in ben and "SHOP-2" not in ben and "boss" not in ben, tool
    # Cleo is a member without an account.
    assert desk.ask("cleo", "search_tickets", query="voucher").startswith("No tickets found")
    assert "SHOP" not in desk.ask("cleo", "search", query="voucher")

    hidden = desk.ask("ben", "read_ticket", ticket="SHOP-2")
    assert hidden == desk.ask("ben", "read_ticket", ticket="SHOP-99")
    assert hidden.startswith("ERROR")

    with desk.world.sessions() as session:
        session.execute(
            update(CardReader)
            .where(CardReader.user_id == desk.world.people["ben"])
            .values(checked_at=func.now() - func.make_interval(0, 0, 0, 8))
        )
        session.commit()
    assert "SHOP" not in desk.ask("ben", "search_tickets", query="voucher")


def test_query_answers_from_tickets_and_a_key_comes_first(desk) -> None:
    desk.world.jira.add(1, "Apple apple", description=doc("apple"))
    desk.world.jira.add(2, "Other thing", description=doc("nothing in common"))
    start(desk, "ada")
    found = desk.ask("ada", "search_tickets", query="apple shop-2")
    assert found.index("SHOP-2") < found.index("SHOP-1")
    desk.ask("ada", "query", question="apple")
    assert "SHOP-1 Apple apple" in desk.models.prompts[-1]
    # Files and tickets share one request for the query.
    assert desk.models.embedded.count("apple") == 1


def test_a_ticket_is_read_with_its_comments(desk) -> None:
    desk.world.jira.add(
        1, "Checkout", description=doc("Broken, see SHOP-2"), comment=comments("Try again")
    )
    desk.world.jira.add(2, "Secret", sees=("ada",))
    start(desk, "ada", "ben")
    ada, ben = (desk.ask(p, "read_ticket", ticket="shop-1") for p in ("ada", "ben"))
    for answer in (ada, ben):
        assert "Broken, see SHOP-2" in answer and "Try again" in answer
    assert "SHOP-2 Secret" in ada and "Secret" not in ben

    desk.world.jira.broken["ada"] = 500
    saved = desk.ask("ada", "read_ticket", ticket="SHOP-1")
    assert "Jira could not be read now" in saved and "Broken" in saved
    assert "Try again" not in saved
    # Jira took the access away after the last sync.
    desk.world.jira.tickets["1"]["sees"] = {"ada"}
    assert desk.ask("ben", "read_ticket", ticket="SHOP-1").startswith("ERROR")


def test_a_named_ticket_is_found_only_by_who_sees_it(desk) -> None:
    text = "After SHOP-2 and SHOP-3, see feature/SHOP-2 and UTF-8"
    desk.world.jira.add(1, "Checkout", description=doc(text))
    desk.world.jira.add(2, "Salaries", sees=("ada",))
    desk.world.jira.add(3, "Refunds")
    start(desk, "ada", "ben")

    def links(person: str) -> dict:
        keys = {"key": ["SHOP-2", "SHOP-3", "SHOP-99", "UTF-8"]}
        return desk.world.client(person).get(f"{desk.world.url}/ticket-links", params=keys).json()

    assert set(links("ada")) == {"SHOP-2", "SHOP-3"}
    # A hidden key looks like one that does not exist.
    assert set(links("ben")) == {"SHOP-3"}
    assert links("cleo") == {}

    for person, seen in (("ada", True), ("ben", False)):
        answer = desk.ask(person, "search_tickets", query="feature", top_k=1)
        body, _, named = answer.partition("Jira tickets named above")
        assert text in body
        assert "SHOP-3 Refunds" in named and f"ticket={links(person)['SHOP-3']}" in named
        assert ("Salaries" in answer) is seen
        assert "SHOP-1 Checkout" not in named
    # Those that the ticket is connected with are in its own list already.
    assert "named above" not in desk.ask("ada", "read_ticket", ticket="SHOP-1")


def test_a_file_that_names_a_ticket_says_which_one(desk, monkeypatch) -> None:
    from api.vectors import Hit

    desk.world.jira.add(1, "Checkout")
    start(desk, "ada")
    named = desk.world.client("ada").get(f"{desk.world.url}/ticket-links", params={"key": "SHOP-1"})
    ids = {k: uuid4() for k in ("chunk_id", "store_file_id", "store_id", "file_id")}
    hit = Hit(
        **ids,
        content="Blocked by SHOP-1.",
        page_no=None,
        score=1.0,
        vector_rank=1,
        lexical_rank=None,
    )
    monkeypatch.setattr(search_service.SearchService, "search", lambda self, **_: [hit])
    monkeypatch.setattr(search_service.SearchService, "search_tickets", lambda self, **_: [])
    for person, seen in (("ada", True), ("cleo", False)):
        answer = desk.ask(person, "search", query="blocked")
        assert "Blocked by SHOP-1." in answer
        assert (named.json()["SHOP-1"] in answer) is seen
        assert ("named above" in answer) is seen


def test_every_ticket_with_a_text_gets_a_summary(desk) -> None:
    desk.world.jira.add(1, "Only a title")
    desk.world.jira.add(4, "Short", description=doc("Small"))
    desk.world.jira.add(2, "Long", description=doc(LONG))
    desk.world.jira.add(3, "Discussed", comment=comments(LONG, "In the end we wait"))
    start(desk, "ada")
    texts = desk.texts()
    assert texts["SHOP-1"].summary is None
    assert {texts[f"SHOP-{n}"].summary for n in (2, 3, 4)} == {desk.models.answer}
    assert len(desk.models.prompts) == 3
    assert any("In the end we wait" in prompt for prompt in desk.models.prompts)
    # What only the comments say is found through the summary.
    assert "SHOP-3" in desk.ask("ada", "search_tickets", query="zebra")

    with desk.world.sessions() as session:
        ids = dict(
            session.execute(
                select(func.split_part(Card.title, " ", 1), Card.id).where(
                    Card.project_id == desk.world.project
                )
            )
            .tuples()
            .all()
        )
        # Nothing of a comment is saved, only the summary made from it.
        for text in session.scalars(select(TicketText.description)):
            assert "In the end" not in text
    client = desk.world.client("ada")
    pages = {k: client.get(f"{desk.world.url}/tickets/{i}").json() for k, i in ids.items()}
    assert pages["SHOP-1"]["summary"] is None and not pages["SHOP-1"]["summary_is_coming"]
    assert pages["SHOP-2"]["summary"] == desk.models.answer


def test_only_a_changed_text_costs_again(desk) -> None:
    desk.world.jira.add(1, "Long", description=doc(LONG))
    start(desk, "ada")
    asked, embedded = len(desk.models.prompts), len(desk.models.embedded)

    desk.world.jira.change(1, status={"name": "Done", "statusCategory": {"key": "done"}})
    desk.world.sync()
    desk.prepare()
    assert (len(desk.models.prompts), len(desk.models.embedded)) == (asked, embedded)

    desk.world.jira.change(1, comment=comments("Now fixed"))
    desk.models.answer = "New summary."
    desk.world.sync()
    desk.prepare()
    assert len(desk.models.prompts) == asked + 1
    assert desk.texts()["SHOP-1"].summary == "New summary."

    desk.world.jira.change(1, description=None, comment=comments())
    desk.world.sync()
    desk.prepare()
    assert desk.texts()["SHOP-1"].summary is None
    assert "New summary" not in desk.ask("ada", "search_tickets", query="summary")
    assert len(desk.models.prompts) == asked + 1


def test_opening_a_changed_ticket_starts_a_new_summary(desk) -> None:
    desk.world.jira.add(1, "Checkout", description=doc("Old text"))
    start(desk, "ada")
    client = desk.world.client("ada")
    [listed] = client.get(f"{desk.world.url}/sources/{desk.world.source_id()}/tickets").json()
    url = f"{desk.world.url}/tickets/{listed['id']}"

    def queued() -> int:
        with desk.world.sessions() as session:
            jobs = select(func.count()).select_from(Job).where(Job.task == "ticket_text_job")
            return session.scalar(jobs)

    before = queued()
    assert client.get(f"{url}/text").json()["summary_is_coming"] is False
    # Only the status changed, so the page is current without a new summary.
    desk.world.jira.change(1, status={"name": "Done", "statusCategory": {"key": "done"}})
    live = client.get(f"{url}/text").json()
    assert (live["ticket"]["status"], live["summary_is_coming"]) == ("Done", False)
    assert "Done" in desk.ask("ada", "read_ticket", ticket="SHOP-1")
    assert queued() == before

    desk.world.jira.change(1, summary="Payment", description=doc("New text"))
    live = client.get(f"{url}/text").json()
    assert (live["ticket"]["title"], live["summary_is_coming"]) == ("SHOP-1 Payment", True)
    assert client.get(url).json()["summary_is_coming"] is True
    assert client.get(url).json()["description"] == "New text"
    assert queued() == before + 1
    # Opening it again asks for nothing more.
    client.get(f"{url}/text")
    assert queued() == before + 1

    desk.models.answer = "About payment."
    desk.prepare()
    page = client.get(url).json()
    assert (page["summary"], page["summary_is_coming"]) == ("About payment.", False)
    asked = len(desk.models.prompts)
    desk.world.sync()
    desk.prepare()
    assert len(desk.models.prompts) == asked
    assert "SHOP-1 Payment" in desk.ask("ada", "search_tickets", query="payment")


def test_a_model_that_fails_is_not_asked_forever(desk) -> None:
    desk.world.jira.add(1, "Long", description=doc(LONG))
    desk.models.broken = True
    start(desk, "ada")
    assert len(desk.models.prompts) == 1
    # Search works without the summary, and the next try waits.
    assert "SHOP-1" in desk.ask("ada", "search_tickets", query="basket")
    desk.prepare()
    assert len(desk.models.prompts) == 1
    for _ in range(4):
        with desk.world.sessions() as session:
            session.execute(update(TicketText).values(claimed_until=None))
            session.commit()
        desk.prepare()
    assert len(desk.models.prompts) == ticket_text_service.MAX_SUMMARY_TRIES


def test_a_failed_search_index_is_tried_again(desk, monkeypatch) -> None:
    desk.world.jira.add(1, "Checkout", description=doc("wombat"))

    def fail(texts):
        raise RuntimeError("model is down")

    with monkeypatch.context() as broken:
        broken.setattr(desk.models, "embed", fail)
        with pytest.raises(RuntimeError, match="model is down"):
            start(desk, "ada")
    desk.prepare()
    assert "SHOP-1" in desk.ask("ada", "search_tickets", query="wombat")


def test_a_summary_stays_while_jira_does_not_answer(desk) -> None:
    desk.world.jira.add(1, "Long", description=doc(LONG))
    start(desk, "ada")
    desk.world.jira.change(1, comment=comments("More"))
    desk.world.sync()
    desk.world.jira.broken["ada"] = 500
    desk.prepare()
    text = desk.texts()["SHOP-1"]
    assert (text.summary, text.summary_tries) == (desk.models.answer, 0)


def test_tickets_from_before_are_read_again_and_a_job_is_queued(desk) -> None:
    desk.world.jira.add(1, "Old", description=doc("wombat"))
    start(desk, "ada")
    with desk.world.sessions() as session:
        session.query(TicketChunk).delete()
        session.query(TicketText).delete()
        session.query(Job).delete()
        session.commit()
    desk.world.sync()
    with desk.world.sessions() as session:
        assert session.scalar(select(Job.payload).where(Job.task == "ticket_text_job")) == {
            "source_id": str(desk.world.source_id())
        }
    desk.prepare()
    assert "SHOP-1" in desk.ask("ada", "search_tickets", query="wombat")
    # Files keep their own table.
    with desk.world.sessions() as session:
        assert not session.scalar(
            select(func.count()).select_from(Chunk).where(Chunk.project_id == desk.world.project)
        )


def test_parts_repeat_the_title() -> None:
    parts = split_ticket("SHOP-1 T", "a" * 4500 + "\n\nend", "Sum")
    assert parts[0] == "SHOP-1 T\n\nSum"
    assert all(part.startswith("SHOP-1 T\n\n") and len(part) < 2100 for part in parts)
    assert "".join(parts).count("a") == 4500 and "end" in parts[-1]
    assert split_ticket("SHOP-1 T", "", None) == ["SHOP-1 T"]
