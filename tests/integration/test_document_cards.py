"""Cards of documents and their sections, with a decision model that answers from a list."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text

from api.services import card_graph_service, file_service
from api.services.file_service import FileService
from engine.config import get_settings
from engine.ingestion import handlers
from engine.ingestion.docling_pipeline import parse_and_chunk
from engine.models import Card, CardConnection, Chunk, DocumentMetadata, File, Store, StoreFile
from engine.providers.decisions import Decision
from engine.queues.postgres_queue import PostgresQueue
from engine.services import (
    CardService,
    SummarizationService,
    document_card_service,
    summarization_service,
)
from engine.services.card_service import Link
from engine.services.change_recorder import Actor
from engine.storage.local import LocalDiskStorage

from .test_card_graph import world  # noqa: F401


class Decider:
    """`links` maps two titles to a kind, and how sure the model is that there is a link and
    that something changed. The first title is the one that says it."""

    def __init__(self) -> None:
        self.links: dict[tuple[str, str], tuple[str, float, float]] = {}
        self.requests: list[tuple[str, dict]] = []
        self.error: Exception | None = None

    def decide(self, input_text, questions):
        self.requests.append((input_text, questions))
        if self.error:
            raise self.error
        titles = {}
        for part in input_text.split("\n\n"):
            label, _, rest = part.partition("\n")
            if label == "THIS TEXT" or label.startswith("CANDIDATE "):
                titles[label] = rest.split("\n")[1].split(": ", 1)[1]
        answers = {}
        for key, question in questions.items():
            number, what = key[1:].split("_")
            own, other = titles["THIS TEXT"], titles[f"CANDIDATE {number}"]
            asked = questions[f"c{number}_link"]["instructions"]
            if asked.index("CANDIDATE") < asked.index("THIS TEXT"):
                own, other = other, own
            side, answer = 0, self.links.get((own, other))
            if answer is None and f"c{number}_change" not in questions:
                side, answer = 1, self.links.get((other, own))
            kind, link, change = answer or ("same_subject", 0.02, 0.02)
            if what == "kind":
                option = kind if kind in question["criteria"] else f"{kind}_{side}"
                option = option if option in question["criteria"] else "same_subject"
                answers[key] = Decision(option, 0.9, {option: 0.9})
            else:
                yes = link if what == "link" else change
                answers[key] = Decision("yes", yes, {"yes": yes, "no": 1 - yes})
        return answers


def section(title: str, body: str = "This text says something about the subject.") -> str:
    return f"## {title}\n\n{body}\n\n"


def set_connections(monkeypatch, *, on: bool) -> None:
    settings = get_settings().model_copy(update={"document_connections": on})
    for module in (document_card_service, summarization_service, card_graph_service):
        monkeypatch.setattr(module, "get_settings", lambda: settings)


@pytest.fixture
def documents(world, offline_tokenizer, monkeypatch, tmp_path):  # noqa: F811
    decider, storage = Decider(), LocalDiskStorage(str(tmp_path))
    set_connections(monkeypatch, on=True)
    monkeypatch.setattr(document_card_service, "get_queue", PostgresQueue)
    monkeypatch.setattr(document_card_service, "get_file_storage", lambda: storage)
    monkeypatch.setattr(document_card_service, "get_decision_provider", lambda: decider)
    with world.sessions() as session:
        store = Store(project_id=world.project, name="S", is_default=True, embedding_dim=768)
        session.add(store)
        session.commit()
        store_id = store.id
    files: dict[str, UUID] = {}

    def chunks(session, file_id, attachment_id, name, content, near) -> None:
        storage.put(f"{world.project}/{file_id}", content.encode(), "text/plain")
        parsed = (
            [content]
            if name.endswith(".pdf")
            else [
                chunk.content
                for chunk in parse_and_chunk(
                    filename=name, data=content.encode(), chunking_strategy=None
                )
            ]
        )
        for ordinal, chunk in enumerate(parsed):
            session.add(
                Chunk(
                    project_id=world.project,
                    store_id=store_id,
                    store_file_id=attachment_id,
                    ordinal=ordinal,
                    content=chunk,
                    embedding=[1.0, near] + [0.0] * 766,
                )
            )

    def add(name, content, *, date=None, precision="day", near=0.0, **file) -> UUID:
        """`near` turns the direction of the embedding, so close numbers mean close texts."""
        file_id = uuid4()
        with world.sessions() as session:
            session.add(
                File(
                    id=file_id,
                    project_id=world.project,
                    filename=name,
                    mime_type="text/plain",
                    byte_size=1,
                    sha256=uuid4().hex * 2,
                    storage_key=f"{world.project}/{file_id}",
                    **{"source_type": "direct_upload", **file},
                )
            )
            session.flush()
            attachment = StoreFile(
                project_id=world.project,
                store_id=store_id,
                file_id=file_id,
                status="completed",
                summary=f"Summary of {name}",
            )
            session.add(attachment)
            session.flush()
            chunks(session, file_id, attachment.id, name, content, near)
            day = datetime.fromisoformat(date).replace(tzinfo=timezone.utc) if date else None
            session.add(
                DocumentMetadata(
                    file_id=file_id,
                    project_id=world.project,
                    event_at=day,
                    event_precision=precision if date else None,
                    entities=["Paywell"],
                    topics=["Payments"],
                )
            )
            session.commit()
        files[name] = file_id
        return file_id

    def change(name, content, near=0.0) -> None:
        with world.sessions() as session:
            attachment = session.scalar(
                select(StoreFile.id).where(StoreFile.file_id == files[name])
            )
            session.execute(text("DELETE FROM chunks WHERE store_file_id = :s"), {"s": attachment})
            chunks(session, files[name], attachment, name, content, near)
            session.commit()

    def connect(*names) -> None:
        for name in names:
            handlers.connect_document_job({"file_id": str(files[name])})
        world.run_jobs()

    def links() -> set[tuple[str, str, str]]:
        with world.sessions() as session:
            # Other tests use the same database.
            own = select(Card.id, Card.title).where(Card.project_id == world.project)
            titles = dict(session.execute(own).all())
            rows = session.scalars(
                select(CardConnection).where(CardConnection.from_card_id.in_(titles))
            ).all()
            saved = {(titles[r.from_card_id], r.kind, titles[r.to_card_id]) for r in rows}
        return saved

    yield SimpleNamespace(
        add=add,
        change=change,
        connect=connect,
        links=links,
        decider=decider,
        files=files,
        storage=storage,
        world=world,
    )
    with world.sessions() as session:
        session.execute(text("DELETE FROM store_files WHERE project_id = :p"), {"p": world.project})
        session.commit()


def test_the_later_section_makes_the_earlier_one_outdated(documents) -> None:
    documents.add(
        "rules.md",
        "# Rules\n\n"
        + section("Time limit", "Everybody can ask for a refund within 14 days after the ride.")
        + section("Payment", "The money goes back to the card that was used for the ride."),
        date="2026-04-01",
    )
    documents.add(
        "log.md", section("Hotels", "Hotels with a contract now have 45 days."), date="2026-06-09"
    )
    documents.decider.links[("Hotels", "Time limit")] = ("makes_outdated", 0.95, 0.9)
    # The order of processing changes nothing.
    documents.connect("rules.md", "log.md")
    expected = {("Hotels", "makes_outdated", "Time limit")}
    assert documents.links() == expected
    documents.connect("rules.md")
    assert documents.links() == expected
    with documents.world.sessions() as session:
        cards = {
            card.title: card
            for card in session.scalars(
                select(Card).where(Card.project_id == documents.world.project)
            )
        }
        assert set(cards) == {"rules.md", "Time limit", "Payment", "log.md", "Hotels"}
        assert (cards["rules.md"].kind, cards["rules.md"].topics) == ("document", ["Payments"])
        assert cards["Payment"].place["name"] == "rules.md"
        assert "14 days" in cards["Time limit"].summary


def test_a_decision_can_replace_another_one_in_the_same_file(documents) -> None:
    log = "\n".join(
        f"### D-{n} — {title}\n\n- Date: 2026-05-{n}.\n- {body}\n"
        for n, title, body in (
            (10, "SMS codes", "Riders log in with a code that arrives by SMS."),
            (20, "Passkeys", "Riders log in with a passkey and no longer with a code."),
        )
    )
    documents.add("decisions.md", f"# Decisions\n\n## Login\n\n{log}", date="2026-05-01")
    documents.decider.links[("D-20 — Passkeys", "D-10 — SMS codes")] = ("replaces", 0.95, 0.95)
    documents.connect("decisions.md")
    assert documents.links() == {("D-20 — Passkeys", "replaces", "D-10 — SMS codes")}


@pytest.mark.parametrize(
    ("link", "change", "saved"), [(0.79, 0.95, False), (0.81, 0.81, True), (0.95, 0.5, False)]
)
def test_only_sure_connections_are_saved(documents, link, change, saved) -> None:
    documents.add("a.md", section("A"), date="2026-01-01")
    documents.add("b.md", section("B"), date="2026-02-01")
    documents.decider.links[("B", "A")] = ("replaces", link, change)
    documents.connect("a.md", "b.md")
    assert bool(documents.links()) is saved


@pytest.mark.parametrize(
    ("first", "second"),
    [((None, "day"), ("2026-02-01", "day")), (("2026-01-01", "year"), ("2026-03-01", "month"))],
)
def test_without_an_order_nothing_is_called_outdated(documents, first, second) -> None:
    documents.add("a.md", section("A"), date=first[0], precision=first[1])
    documents.add("b.md", section("B"), date=second[0], precision=second[1])
    documents.decider.links[("B", "A")] = ("makes_outdated", 0.99, 0.99)
    documents.connect("a.md", "b.md")
    assert documents.links() == set()
    # A decision does not need a date, and both can be the one that decides.
    documents.decider.links[("B", "A")] = ("decides", 0.99, 0.0)
    documents.change("a.md", section("A", "The text is new, so this section is compared again."))
    documents.connect("a.md")
    assert documents.links() == {("B", "decides", "A")}


def test_numbers_give_the_order_on_the_same_day(documents) -> None:
    text = section("D-9 — Codes") + section("D-10 — Passkeys") + section("Notes")
    documents.add("log.md", text, date="2026-05-01")
    documents.decider.links = {
        ("D-10 — Passkeys", "D-9 — Codes"): ("replaces", 0.95, 0.95),
        ("Notes", "D-9 — Codes"): ("replaces", 0.95, 0.95),
    }
    documents.connect("log.md")
    assert documents.links() == {("D-10 — Passkeys", "replaces", "D-9 — Codes")}


def test_a_date_in_the_title_gives_the_order(documents) -> None:
    text = section("Meeting 2026-05-01") + section("Meeting 2026-05-08")
    documents.add("meetings.md", text, date="2026-05-01", precision="month")
    documents.decider.links[("Meeting 2026-05-08", "Meeting 2026-05-01")] = ("replaces", 0.95, 0.95)
    documents.connect("meetings.md")
    assert documents.links() == {("Meeting 2026-05-08", "replaces", "Meeting 2026-05-01")}


def test_a_change_is_saved_next_to_the_kind(documents) -> None:
    documents.add("plan.md", section("Plan"), date="2026-01-01")
    documents.add("work.md", section("Work") + section("Talk"), date="2026-02-01")
    documents.decider.links = {
        ("Work", "Plan"): ("carries_out", 0.95, 0.9),
        ("Talk", "Plan"): ("same_subject", 0.95, 0.9),
    }
    documents.connect("plan.md", "work.md")
    assert documents.links() == {
        ("Work", "carries_out", "Plan"),
        ("Work", "makes_outdated", "Plan"),
        ("Talk", "makes_outdated", "Plan"),
    }


def test_inside_a_file_only_changes_are_saved(documents) -> None:
    text = section("D-9 — Codes") + section("D-10 — Passkeys")
    documents.add("log.md", text, date="2026-05-01")
    documents.decider.links[("D-10 — Passkeys", "D-9 — Codes")] = ("decides", 0.95, 0.1)
    documents.connect("log.md")
    assert documents.links() == set()


def test_the_same_subject_is_not_saved_between_documents(documents) -> None:
    documents.add("a.md", section("A"), date="2026-01-01")
    documents.add("b.md", section("B"), date="2026-02-01")
    documents.decider.links[("B", "A")] = ("same_subject", 0.99, 0.0)
    documents.connect("a.md", "b.md")
    assert documents.links() == set()


def test_names_connect_without_a_model(documents, monkeypatch) -> None:
    monkeypatch.setattr(document_card_service, "get_decision_provider", lambda: None)
    documents.add(
        "plan.md",
        section("Address", "See [the rule](../docs/My%20rules.md#d-7--time-limit) for the limit.")
        + section("Key", "This was decided in D-8 and nobody objected to it, like UTF-8.")
        + section("File", "The file My rules.md is not found, but notes.txt is, and README.md.")
        + section("Web", "Read https://example.com/notes.txt or [this](https://example.com/a.md)."),
    )
    documents.add("My rules.md", section("D-7 — Time limit") + section("D-8: Payment"))
    documents.add("notes.txt", "Just a few notes about the project, without any titles in it.")
    for name in ("README.md", "readme.md"):
        documents.add(name, "Two files have this name, so nobody knows which one is meant.")
    expected = {
        ("Address", "mentions", "D-7 — Time limit"),
        ("Key", "mentions", "D-8: Payment"),
        ("File", "mentions", "notes.txt"),
        ("Web", "mentions", "notes.txt"),
    }
    # Also when the file with the name comes later.
    documents.connect(*documents.files)
    assert documents.links() == expected
    documents.connect(*documents.files)
    assert documents.links() == expected


def test_a_second_file_with_the_same_name_ends_the_connection(documents, monkeypatch) -> None:
    monkeypatch.setattr(document_card_service, "get_decision_provider", lambda: None)
    documents.add("README.md", section("Start"))
    documents.add("plan.md", section("Plan", "Everything else about this is in README.md."))
    documents.connect("README.md", "plan.md")
    assert documents.links() == {("Plan", "mentions", "README.md")}
    documents.add("readme.md", section("Other"))
    documents.connect("readme.md")
    assert documents.links() == set()


def test_only_changed_sections_are_compared_again(documents) -> None:
    documents.add("a.md", section("A"), date="2026-01-01")
    documents.add("b.md", section("B") + section("C"), date="2026-02-01")
    documents.decider.links[("B", "A")] = ("decides", 0.95, 0.0)
    documents.connect("a.md", "b.md")
    assert len(documents.decider.requests) == 3
    documents.connect("a.md", "b.md")
    assert len(documents.decider.requests) == 3

    documents.decider.links.clear()
    documents.change("b.md", section("B", "Something completely different is written here now."))
    documents.connect("b.md")
    assert len(documents.decider.requests) == 4
    assert "Something completely different" in documents.decider.requests[-1][0]
    assert documents.links() == set()
    with documents.world.sessions() as session:
        assert set(
            session.scalars(select(Card.title).where(Card.project_id == documents.world.project))
        ) == {"a.md", "A", "b.md", "B"}


def test_connections_that_were_not_asked_about_stay(documents, monkeypatch) -> None:
    monkeypatch.setattr(document_card_service, "_CONNECTED_BEFORE", 0)
    documents.add("a.md", section("A"))
    documents.connect("a.md")
    documents.world.save("VEL-1")
    with documents.world.sessions() as session:
        a = session.scalar(
            select(Card.id)
            .where(Card.project_id == documents.world.project)
            .where(Card.title == "A")
        )
        link = Link(documents.world.cards["VEL-1"], a, "makes_outdated", "model")
        CardService(session).replace_model_links(a, [link], asked={link.from_card_id})
        session.commit()
    documents.change("a.md", section("A", "The text is new, so this section is compared again."))
    documents.connect("a.md")
    assert documents.links() == {("Card VEL-1", "makes_outdated", "A")}


def test_a_failing_model_keeps_the_cards_and_asks_again(documents) -> None:
    documents.add("a.md", section("A"), date="2026-01-01")
    documents.add("b.md", section("B"), date="2026-02-01")
    documents.decider.links[("B", "A")] = ("decides", 0.95, 0.0)
    documents.connect("a.md")
    documents.decider.error = RuntimeError("503")
    handlers.connect_document_job({"file_id": str(documents.files["b.md"])})
    with documents.world.sessions() as session:
        b = session.scalar(
            select(Card.id)
            .where(Card.project_id == documents.world.project)
            .where(Card.title == "B")
        )
    with pytest.raises(RuntimeError):
        handlers.compare_sections_job({"card_ids": [str(b)]})
    documents.decider.error = None
    documents.world.run_jobs()
    assert documents.links() == {("B", "decides", "A")}


def test_the_closest_sections_are_asked_and_archived_ones_are_not(documents) -> None:
    documents.add("start.md", section("Start"))
    for n in range(12):
        documents.add(f"n{n:02}.md", section(f"N{n:02}"), near=0.1 * (n + 1))
    documents.add("gone.md", section("Gone"), archived_at=datetime.now(timezone.utc))
    documents.connect(*[name for name in documents.files if name != "start.md"], "start.md")
    asked, questions = documents.decider.requests[-1]
    assert len([key for key in questions if key.endswith("_link")]) == 8
    assert "N07" in asked and "N08" not in asked and "Gone" not in asked


def test_a_hidden_document_can_be_connected_but_is_not_shown(documents) -> None:
    documents.add(
        "drive.md",
        section("Secret", "The secret plan is to close the office in May."),
        date="2026-01-01",
        source_type="connector",
    )
    documents.add("open.md", section("Open"), date="2026-02-01")
    documents.decider.links[("Open", "Secret")] = ("carries_out", 0.95, 0.0)
    documents.connect("drive.md", "open.md")
    assert len(documents.links()) == 1
    with documents.world.sessions() as session:
        card = session.scalar(
            select(Card)
            .where(Card.project_id == documents.world.project)
            .where(Card.title == "Open")
        )
        documents.world.cards["Open"] = card.id
        saved = {column.name: getattr(card, column.name) for column in Card.__table__.columns}
        assert "secret" not in str(saved).lower()
    assert documents.world.connected("mara", "Open") == []


def test_other_files_have_a_section_for_each_chunk(documents) -> None:
    documents.add("scan.pdf", "Payment terms\nThe invoice has to be paid within thirty days.")
    documents.connect("scan.pdf")
    with documents.world.sessions() as session:
        card = session.scalar(
            select(Card)
            .where(Card.project_id == documents.world.project)
            .where(Card.kind == "section")
        )
        assert (card.title, card.summary[:11]) == ("Payment terms", "The invoice")


def test_turned_off_there_are_no_cards(documents, monkeypatch) -> None:
    set_connections(monkeypatch, on=False)
    documents.add("a.md", section("A"))
    documents.connect("a.md")
    with documents.world.sessions() as session:
        assert (
            session.scalars(select(Card).where(Card.project_id == documents.world.project)).all()
            == []
        )
    assert documents.decider.requests == []


def test_many_documents_at_once(documents) -> None:
    titles = [f"Section {n:02}" for n in range(9)]
    for n, title in enumerate(titles):
        documents.add(f"d{n:02}.md", section(title), date=f"2026-01-{n + 1:02}")
    pairs = [(new, old) for i, new in enumerate(titles) for old in titles[:i]]
    documents.decider.links = {pair: ("decides", 0.95, 0.0) for pair in pairs}
    with ThreadPoolExecutor(4) as pool:
        jobs = [{"file_id": str(file_id)} for file_id in documents.files.values()]
        list(pool.map(handlers.connect_document_job, jobs))
        with documents.world.sessions() as session:
            ids = session.scalars(
                select(Card.id)
                .where(Card.project_id == documents.world.project)
                .where(Card.kind == "section")
            ).all()
        list(pool.map(handlers.compare_sections_job, [{"card_ids": [str(i)]} for i in ids]))
    documents.world.run_jobs()
    assert documents.links() == {(new, "decides", old) for new, old in pairs}


def test_files_that_name_each_other_can_be_processed_at_once(documents) -> None:
    names = [f"f{n}.md" for n in range(8)]
    body = "This text needs all of these files: " + ", ".join(names)
    for name in names:
        documents.add(name, "".join(section(f"{name} part {n}", body) for n in range(3)))
    jobs = [{"file_id": str(file_id)} for file_id in documents.files.values()]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(handlers.connect_document_job, jobs))
        with documents.world.sessions() as session:
            ids = session.scalars(
                select(Card.id)
                .where(Card.project_id == documents.world.project)
                .where(Card.kind == "section")
            ).all()
        list(pool.map(handlers.compare_sections_job, [{"card_ids": [str(i)]} for i in ids]))
    documents.world.run_jobs()
    assert len(documents.links()) == 8 * 3 * 7


def test_the_summary_starts_it_and_deleting_the_file_ends_it(
    documents, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(summarization_service, "get_queue", PostgresQueue)
    monkeypatch.setattr(file_service, "get_file_storage", lambda: LocalDiskStorage(str(tmp_path)))
    file_id = documents.add("a.md", section("A"))
    project = documents.world.project
    reply = {"summary": "A new summary.", "label": "Other", "topics": ["Refunds"]}
    llm = SimpleNamespace(generate=lambda *_: json.dumps(reply))
    with documents.world.sessions() as session:
        attachment = session.scalar(select(StoreFile.id).where(StoreFile.file_id == file_id))
        SummarizationService(session, llm=llm).summarize_store_file(attachment, force=True)
    documents.world.run_jobs()
    with documents.world.sessions() as session:
        card = session.scalar(
            select(Card)
            .where(Card.project_id == documents.world.project)
            .where(Card.kind == "document")
        )
        assert (card.summary, card.topics) == ("A new summary.", ["Refunds"])
        assert documents.world.count_cards() == 2
        actor = Actor.web(documents.world.people["mara"])
        FileService(session).delete(project, file_id, actor=actor)
    documents.world.run_jobs()
    assert documents.world.count_cards() == 0


def test_a_file_without_a_summary_is_skipped(documents) -> None:
    file_id = documents.add("a.md", section("A"))
    with documents.world.sessions() as session:
        session.execute(
            text("UPDATE store_files SET summary = NULL WHERE file_id = :f"), {"f": file_id}
        )
        session.commit()
    documents.connect("a.md")
    with documents.world.sessions() as session:
        assert (
            session.scalars(select(Card).where(Card.project_id == documents.world.project)).all()
            == []
        )
