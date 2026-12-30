"""Cards of documents and their connections, with a decision model that only answers from a list."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text

from api.services import file_service
from api.services.file_service import FileService
from engine.ingestion import handlers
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
from engine.services.document_card_service import DocumentCardService
from engine.storage.local import LocalDiskStorage

from .test_card_graph import graph, world  # noqa: F401


class Decider:
    """`links` maps two names, newer first, to a kind and a probability."""

    def __init__(self) -> None:
        self.links: dict[tuple[str, str], tuple[str, float]] = {}
        self.requests: list[tuple[str, dict]] = []
        self.error: Exception | None = None

    def decide(self, input_text, questions):
        self.requests.append((input_text, questions))
        if self.error:
            raise self.error
        names = {}
        for part in input_text.split("\n\nCANDIDATE "):
            head, _, rest = part.partition("\n")
            label = head if head == "THE DOCUMENT" else f"CANDIDATE {head}"
            names[label] = rest.split("\n")[1]
        answers = {}
        for key, question in questions.items():
            candidate = f"CANDIDATE {key[1:].split('_')[0]}"
            asked = question["instructions"]
            own_first = asked.index("THE DOCUMENT") < asked.index(candidate)
            pair = (names["THE DOCUMENT"], names[candidate])
            kind, yes = self.links.get(pair if own_first else pair[::-1], ("same_subject", 0.02))
            answers[key] = (
                Decision("yes" if yes >= 0.5 else "no", yes, {"yes": yes, "no": 1 - yes})
                if question["type"] == "noul"
                else Decision(kind, 0.9, {kind: 0.9})
            )
        return answers


@pytest.fixture
def documents(world, graph, monkeypatch):  # noqa: F811
    decider = Decider()
    monkeypatch.setattr(document_card_service, "get_graph", lambda: graph)
    monkeypatch.setattr(document_card_service, "get_decision_provider", lambda: decider)
    with world.sessions() as session:
        store = Store(project_id=world.project, name="Default", is_default=True, embedding_dim=768)
        session.add(store)
        session.commit()
        store_id = store.id
    files: dict[str, UUID] = {}

    def add(
        name, content="Nothing special.", *, date=None, precision="day", near=0.0, **file
    ) -> UUID:
        """`near` turns the direction of the embedding, so close numbers mean close passages."""
        with world.sessions() as session:
            row = File(
                project_id=world.project,
                filename=name,
                mime_type="text/plain",
                byte_size=1,
                sha256=uuid4().hex * 2,
                storage_key=f"{world.project}/{name}",
                **{"source_type": "direct_upload", **file},
            )
            session.add(row)
            session.flush()
            attachment = StoreFile(
                project_id=world.project,
                store_id=store_id,
                file_id=row.id,
                status="completed",
                summary=f"Summary of {name}",
            )
            session.add(attachment)
            session.flush()
            session.add(
                Chunk(
                    project_id=world.project,
                    store_id=store_id,
                    store_file_id=attachment.id,
                    ordinal=0,
                    content=content,
                    embedding=[1.0, near] + [0.0] * 766,
                )
            )
            session.add(
                DocumentMetadata(
                    file_id=row.id,
                    project_id=world.project,
                    event_at=datetime.fromisoformat(date).replace(tzinfo=timezone.utc)
                    if date
                    else None,
                    event_precision=precision if date else None,
                    entities=["Paywell"],
                    topics=["Payments"],
                )
            )
            session.commit()
            files[name] = row.id
            return row.id

    def connect(*names) -> None:
        for name in names:
            handlers.connect_document_job({"file_id": str(files[name])})
        world.run_jobs()

    def links() -> set[tuple[str, str, str, str]]:
        with world.sessions() as session:
            titles = dict(session.execute(select(Card.id, Card.title)).all())
            rows = session.scalars(select(CardConnection)).all()
            saved = {
                (titles[r.from_card_id], r.kind, titles[r.to_card_id], r.found_by) for r in rows
            }
            in_graph = {
                (titles[li.card_id], li.kind, titles[li.other_id], li.found_by)
                for li in graph.links(world.project, list(titles))
                if li.outgoing
            }
        assert in_graph == saved
        return saved

    yield SimpleNamespace(
        add=add, connect=connect, links=links, decider=decider, files=files, world=world
    )
    with world.sessions() as session:
        session.execute(text("DELETE FROM store_files WHERE project_id = :p"), {"p": world.project})
        session.commit()


def test_the_newer_document_makes_the_older_one_outdated(documents) -> None:
    documents.add("rules.md", "Refunds within 14 days.", date="2026-04-01")
    documents.add("new.md", "Hotels have 45 days.", date="2026-06-09")
    documents.decider.links[("new.md", "rules.md")] = ("makes_outdated", 0.95)
    # The order of processing changes nothing.
    documents.connect("rules.md", "new.md")
    expected = {("new.md", "makes_outdated", "rules.md", "model")}
    assert documents.links() == expected
    documents.connect("rules.md")
    assert documents.links() == expected
    asked, _ = documents.decider.requests[-1]
    assert "Refunds within 14 days." in asked and "Hotels have 45 days." in asked
    with documents.world.sessions() as session:
        card = session.scalar(select(Card).where(Card.title == "rules.md"))
        assert (card.kind, card.topics, card.exact_words) == ("document", ["Payments"], ["Paywell"])


@pytest.mark.parametrize(("yes", "saved"), [(0.79, False), (0.81, True)])
def test_only_sure_connections_are_saved(documents, yes, saved) -> None:
    documents.add("a.md", date="2026-01-01")
    documents.add("b.md", date="2026-02-01")
    documents.decider.links[("b.md", "a.md")] = ("replaces", yes)
    documents.connect("a.md", "b.md")
    assert bool(documents.links()) is saved


@pytest.mark.parametrize(
    ("first", "second"),
    [((None, "day"), ("2026-02-01", "day")), (("2026-01-01", "year"), ("2026-03-01", "month"))],
)
def test_without_an_order_only_the_subject_can_be_the_same(documents, first, second) -> None:
    documents.add("a.md", date=first[0], precision=first[1])
    documents.add("b.md", date=second[0], precision=second[1])
    documents.decider.links[("b.md", "a.md")] = ("makes_outdated", 0.99)
    documents.connect("a.md", "b.md")
    _, questions = documents.decider.requests[-1]
    assert list(questions) == ["c1_link"]
    assert documents.links() == {("b.md", "same_subject", "a.md", "model")}


def test_file_names_connect_without_a_model(documents, monkeypatch) -> None:
    monkeypatch.setattr(document_card_service, "get_decision_provider", lambda: None)
    documents.add("plan.md", "See [the rules](../docs/Refund%20rules.md) and README.md.")
    documents.add("Refund rules.md", "Nothing.")
    documents.add("README.md", "One.")
    documents.add("readme.md", "Two.")
    documents.connect("plan.md", "Refund rules.md", "README.md", "readme.md")
    # Two files are called README.md, so nobody knows which one is meant.
    assert documents.links() == {("plan.md", "mentions", "Refund rules.md", "source")}
    documents.connect("plan.md")
    assert documents.links() == {("plan.md", "mentions", "Refund rules.md", "source")}


def test_a_changed_document_loses_its_old_connection(documents) -> None:
    documents.add("a.md", date="2026-01-01")
    documents.add("b.md", date="2026-02-01")
    documents.decider.links[("b.md", "a.md")] = ("replaces", 0.95)
    documents.connect("a.md", "b.md")
    documents.decider.links.clear()
    documents.connect("a.md")
    assert documents.links() == set()


def test_connections_that_were_not_asked_about_stay(documents, monkeypatch) -> None:
    monkeypatch.setattr(document_card_service, "_CONNECTED_BEFORE", 0)
    documents.add("a.md")
    documents.connect("a.md")
    world = documents.world  # noqa: F811
    world.save("VEL-1")
    with world.sessions() as session:
        a = session.scalar(select(Card.id).where(Card.title == "a.md"))
        CardService(session).replace_document_links(
            a, [Link(world.cards["VEL-1"], a, "makes_outdated", "model")], asked=set()
        )
        session.commit()
    documents.connect("a.md")
    assert documents.links() == {("Card VEL-1", "makes_outdated", "a.md", "model")}


def test_a_failing_model_keeps_the_card_and_repeats_the_job(documents) -> None:
    documents.add("a.md")
    documents.add("b.md")
    documents.connect("a.md")
    documents.decider.error = RuntimeError("503")
    with pytest.raises(RuntimeError):
        documents.connect("b.md")
    documents.world.run_jobs()
    with documents.world.sessions() as session:
        assert set(session.scalars(select(Card.title))) == {"a.md", "b.md"}


def test_the_closest_documents_are_asked_and_archived_ones_are_not(documents) -> None:
    documents.add("start.md")
    for n in range(12):
        documents.add(f"n{n:02}.md", near=0.1 * (n + 1))
    documents.add("archived.md", archived_at=datetime.now(timezone.utc))
    documents.connect(*[name for name in documents.files if name != "start.md"], "start.md")
    asked, questions = documents.decider.requests[-1]
    assert len(questions) == 8
    assert "n07.md" in asked and "n08.md" not in asked and "archived.md" not in asked


def test_a_hidden_document_can_be_connected_but_is_not_shown(documents) -> None:
    documents.add("drive.md", "The secret plan.", date="2026-01-01", source_type="connector")
    documents.add("open.md", date="2026-02-01")
    documents.decider.links[("open.md", "drive.md")] = ("carries_out", 0.95)
    documents.connect("drive.md", "open.md")
    world = documents.world  # noqa: F811
    assert len(documents.links()) == 1
    with world.sessions() as session:
        card = session.scalar(select(Card).where(Card.title == "open.md"))
        world.cards["open.md"] = card.id
        assert "secret" not in str({c.name: getattr(card, c.name) for c in Card.__table__.columns})
    assert world.connected("mara", "open.md") == []


def test_without_a_graph_there_are_no_cards(documents, monkeypatch) -> None:
    monkeypatch.setattr(document_card_service, "get_graph", lambda: None)
    documents.add("a.md")
    documents.connect("a.md")
    with documents.world.sessions() as session:
        assert session.scalars(select(Card)).all() == []
    assert documents.decider.requests == []


def test_a_deleted_file_leaves_the_graph(documents, graph) -> None:  # noqa: F811
    documents.add("a.md")
    documents.connect("a.md")
    world = documents.world  # noqa: F811
    with world.sessions() as session:
        [card] = session.scalars(select(Card)).all()
        card_id, file_id = card.id, card.file_id
        assert graph.item_ids(world.project, None, 10) == [card_id]
        session.execute(text("DELETE FROM store_files WHERE file_id = :f"), {"f": file_id})
        session.execute(text("DELETE FROM files WHERE id = :f"), {"f": file_id})
        CardService(session).remove_from_graph([card_id])
        session.commit()
    world.run_jobs()
    assert graph.item_ids(world.project, None, 10) == []


def test_a_file_without_a_summary_is_skipped(documents) -> None:
    file_id = documents.add("a.md")
    with documents.world.sessions() as session:
        session.execute(
            text("UPDATE store_files SET summary = NULL WHERE file_id = :f"), {"f": file_id}
        )
        session.commit()
        DocumentCardService(session).connect(file_id)
        assert session.scalars(select(Card)).all() == []


def test_a_second_file_with_the_same_name_ends_the_connection(documents, monkeypatch) -> None:
    monkeypatch.setattr(document_card_service, "get_decision_provider", lambda: None)
    documents.add("README.md")
    documents.add("plan.md", "See README.md.")
    documents.connect("README.md", "plan.md")
    assert documents.links() == {("plan.md", "mentions", "README.md", "source")}
    documents.add("readme.md")
    documents.connect("readme.md")
    assert documents.links() == set()


def test_many_documents_at_once(documents) -> None:
    names = [f"d{n:02}.md" for n in range(9)]
    for n, name in enumerate(names):
        documents.add(name, date=f"2026-01-{n + 1:02}")
    pairs = [(new, old) for i, new in enumerate(names) for old in names[:i]]
    documents.decider.links = {pair: ("replaces", 0.95) for pair in pairs}
    jobs = [{"file_id": str(documents.files[name])} for name in names]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(handlers.connect_document_job, jobs))
    documents.world.run_jobs()
    assert documents.links() == {(new, "replaces", old, "model") for new, old in pairs}


def test_the_summary_starts_it_and_deleting_the_file_ends_it(
    documents, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(summarization_service, "get_graph", lambda: object())
    monkeypatch.setattr(summarization_service, "get_queue", PostgresQueue)
    monkeypatch.setattr(file_service, "get_file_storage", lambda: LocalDiskStorage(str(tmp_path)))
    file_id = documents.add("a.md")
    world = documents.world  # noqa: F811
    reply = {"summary": "A new summary.", "label": "Other", "topics": ["Refunds"]}
    llm = SimpleNamespace(generate=lambda *_: json.dumps(reply))
    with world.sessions() as session:
        attachment = session.scalar(select(StoreFile.id).where(StoreFile.file_id == file_id))
        SummarizationService(session, llm=llm).summarize_store_file(attachment, force=True)
    world.run_jobs()
    with world.sessions() as session:
        card = session.scalar(select(Card))
        assert (card.summary, card.topics) == ("A new summary.", ["Refunds"])
        assert world.graph.item_ids(world.project, None, 10) == [card.id]
        FileService(session).delete(world.project, file_id, actor=Actor.web(world.people["mara"]))
    world.run_jobs()
    assert world.graph.item_ids(world.project, None, 10) == []
