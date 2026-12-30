"""Cards, their connections in the graph database, and that nobody sees more than they may.

They also need a graph database: set `TEST_GRAPH_URL` and `TEST_GRAPH_PASSWORD`. The queries must
work in ArcadeDB and Neo4j. For Neo4j set `TEST_GRAPH_USER` and `TEST_GRAPH_DATABASE` to neo4j."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.orm import sessionmaker

from api.services import card_graph_service
from api.services.card_graph_service import CardGraphService, CardNotFoundError
from engine.cards import CardDraft, Connection
from engine.graph.store import GraphStore
from engine.ingestion import handlers
from engine.models import Card, CardConnection, CardReader, File, Job, Project, User
from engine.queues import runner
from engine.queues.base import TASKS
from engine.queues.postgres_queue import PostgresQueue
from engine.readers import NOBODY, Reader, read_as
from engine.repositories import CardRepository
from engine.services import CardService, card_service


@pytest.fixture(scope="session")
def graph():
    url = os.environ.get("TEST_GRAPH_URL")
    if not url:
        pytest.skip("TEST_GRAPH_URL is not set")
    store = GraphStore(
        url,
        os.environ.get("TEST_GRAPH_USER", "root"),
        os.environ.get("TEST_GRAPH_PASSWORD", ""),
        os.environ.get("TEST_GRAPH_DATABASE", "tride"),
    )
    yield store
    store.close()


class World:
    """A project with people and cards. `run_jobs` does the work that saving queued."""

    def __init__(self, sessions, graph) -> None:
        self.sessions, self.graph = sessions, graph
        self.people: dict[str, UUID] = {}
        self.cards: dict[str, UUID] = {}
        with sessions() as session:
            people = {n: User(email=f"{n}-{uuid4().hex}@example.com") for n in ("mara", "ines")}
            session.add_all(people.values())
            session.flush()
            projects = [
                Project(name=n, slug=uuid4().hex, created_by_user_id=people["mara"].id)
                for n in ("A", "B")
            ]
            session.add_all(projects)
            session.commit()
            self.project, self.other_project = (p.id for p in projects)
            self.people = {name: user.id for name, user in people.items()}

    def save(self, name, readers=("mara", "ines"), to=(), project=None, **values) -> UUID:
        """`to` holds names or (name, kind)."""
        draft = CardDraft(
            **{
                "source": "jira",
                "external_id": name,
                "kind": "ticket",
                "title": f"Card {name}",
                "summary": f"Summary of {name}",
                "connections": [
                    Connection(to_card_id=self.cards[t], kind=kind, found_by="source")
                    for t, kind in ((x, "replaces") if isinstance(x, str) else x for x in to)
                ],
                **values,
            }
        )
        with self.sessions() as session:
            service = CardService(session)
            card_id = service.save(project or self.project, draft)
            service.set_readers(card_id, [self.people[r] for r in readers])
            session.commit()
        self.cards[name] = card_id
        return card_id

    def run_jobs(self) -> None:
        while PostgresQueue().run_next():
            pass
        with self.sessions() as session:
            assert session.scalars(select(Job.last_error)).all() == []

    def names(self, ids) -> list[str]:
        by_id = {card_id: name for name, card_id in self.cards.items()}
        return [by_id[i] for i in ids]

    def connected(self, person, name, steps=1, project=None) -> list[str]:
        with self.sessions() as session:
            user = self.people[person] if person else None
            read_as(session, Reader(user, project or self.project) if user else NOBODY)
            service = CardGraphService(session)
            found = service.connected(project or self.project, self.cards[name], steps=steps)
            return self.names(c.card.id for c in found)

    def related(self, person, name) -> list[str]:
        with self.sessions() as session:
            read_as(session, Reader(self.people[person], self.project))
            found = CardGraphService(session).related(self.project, self.cards[name])
            return self.names(c.id for c in found)


@pytest.fixture
def world(database_url, graph, monkeypatch):
    engine = create_engine(database_url)
    sessions = sessionmaker(engine)
    for module in (runner, handlers):
        monkeypatch.setattr(module, "get_sessionmaker", lambda: sessions)
    monkeypatch.setattr("engine.queues.postgres_queue.get_sessionmaker", lambda: sessions)
    for module in (card_service, card_graph_service, handlers):
        monkeypatch.setattr(module, "get_graph", lambda: graph)
    monkeypatch.setattr(card_service, "get_queue", PostgresQueue)
    world = World(sessions, graph)
    yield world
    for project in (world.project, world.other_project):
        graph.remove_project(project)
    with sessions() as session:
        session.execute(delete(Job))
        session.execute(delete(Project).where(Project.id.in_([world.project, world.other_project])))
        session.commit()
    engine.dispose()


# --- Who sees what ---


def test_a_hidden_card_is_not_shown_and_not_passed_through(world) -> None:
    world.save("far")
    world.save("private", readers=["ines"], to=["far"])
    world.save("near")
    world.save("start", to=["private", "near"])
    world.run_jobs()

    assert set(world.connected("ines", "start", steps=2)) == {"private", "near", "far"}
    # "far" is visible to Mara, but the only way there leads through the hidden card.
    assert world.connected("mara", "start", steps=2) == ["near"]
    assert world.connected("mara", "far") == []


def test_a_hidden_start_is_not_found(world) -> None:
    world.save("private", readers=["ines"], topics=["Lisbon"])
    world.run_jobs()
    with pytest.raises(CardNotFoundError):
        world.connected("mara", "private")
    with pytest.raises(CardNotFoundError):
        world.related("mara", "private")
    with pytest.raises(CardNotFoundError):
        world.connected(None, "private")


def test_access_ends_when_it_was_not_checked_for_a_week(world) -> None:
    world.save("old")
    world.save("start", to=["old"])
    world.run_jobs()
    assert world.connected("mara", "start") == ["old"]
    with world.sessions() as session:
        session.execute(
            update(CardReader)
            .where(CardReader.card_id == world.cards["old"])
            .values(checked_at=datetime.now(timezone.utc) - timedelta(days=8))
        )
        session.commit()
    assert world.connected("mara", "start") == []


def _add_file(world, name: str, source_type: str) -> UUID:
    with world.sessions() as session:
        file = File(
            project_id=world.project,
            filename=name,
            mime_type="text/plain",
            byte_size=1,
            sha256=uuid4().hex * 2,
            storage_key=name,
            source_type=source_type,
        )
        session.add(file)
        session.commit()
        return file.id


def test_a_document_has_the_readers_of_its_file(world) -> None:
    for name, source_type in (("uploaded", "direct_upload"), ("drive", "connector")):
        file_id = _add_file(world, name, source_type)
        # Readers saved by mistake do not open a hidden file.
        world.save(name, source="file", kind="document", file_id=file_id)
    world.save("start", to=["uploaded", "drive"])
    world.run_jobs()
    assert world.connected("mara", "start") == ["uploaded"]
    # Without a person only uploaded files are visible.
    assert world.connected(None, "uploaded") == []
    with pytest.raises(CardNotFoundError):
        world.connected(None, "start")


def test_connections_in_the_database_need_both_cards(world) -> None:
    world.save("private", readers=["ines"])
    world.save("start", to=["private"])
    with world.sessions() as session:
        read_as(session, Reader(world.people["mara"], world.project))
        assert CardRepository(session).connections_from(world.cards["start"]) == []
        read_as(session, Reader(world.people["ines"], world.project))
        assert len(CardRepository(session).connections_from(world.cards["start"])) == 1


def test_projects_do_not_share_a_graph(world) -> None:
    world.save("here", topics=["Payments"], people=[{"key": "1", "name": "Mara"}])
    world.save(
        "there",
        project=world.other_project,
        topics=["Payments"],
        people=[{"key": "1", "name": "Mara"}],
    )
    # A connection to another project is not saved.
    world.save("start", to=["here", "there"], topics=["payments"])
    world.run_jobs()
    assert world.connected("mara", "start") == ["here"]
    assert world.related("mara", "start") == ["here"]


# --- What is connected ---


def test_shared_topics_and_people_with_the_most_first(world) -> None:
    mara = {"key": "7", "name": "Mara"}
    world.save("one", topics=["Login"])
    world.save("two", topics=["login"], people=[mara])
    world.save("private", readers=["ines"], topics=["Login"], people=[mara])
    world.save("neither", topics=["Refunds"])
    world.save("start", topics=["LOGIN"], people=[mara])
    world.run_jobs()
    assert world.related("mara", "start") == ["two", "one"]


def test_the_kind_and_direction_of_a_connection(world) -> None:
    world.save("old")
    world.save("new", to=["old"])
    world.run_jobs()
    with world.sessions() as session:
        read_as(session, Reader(world.people["mara"], world.project))
        service = CardGraphService(session)
        [seen_from_new] = service.connected(world.project, world.cards["new"])
        [seen_from_old] = service.connected(world.project, world.cards["old"])
    assert (seen_from_new.kind, seen_from_new.outgoing) == ("replaces", True)
    assert (seen_from_old.kind, seen_from_old.outgoing) == ("replaces", False)
    assert seen_from_old.card.title == "Card new"


def test_saving_again_replaces_the_card(world) -> None:
    world.save("a")
    world.save("b")
    first = world.save("start", to=["a"], topics=["Login"])
    world.run_jobs()
    assert world.save("start", to=["b"], title="New title") == first
    world.run_jobs()
    assert world.connected("mara", "start") == ["b"]
    assert world.connected("mara", "a") == []
    with world.sessions() as session:
        assert session.get(Card, first).title == "New title"


def test_a_job_that_runs_twice_changes_nothing(world) -> None:
    world.save("a")
    world.save("start", to=["a", ("a", "same_subject")])
    world.run_jobs()
    handlers.graph_card_job({"card_id": str(world.cards["start"])})
    assert sorted(world.graph.links(world.project, [world.cards["start"]]), key=str) == sorted(
        set(world.graph.links(world.project, [world.cards["start"]])), key=str
    )
    assert world.connected("mara", "start") == ["a", "a"]


def test_a_deleted_card_leaves_the_graph(world) -> None:
    world.save("gone")
    world.save("start", to=["gone"])
    world.run_jobs()
    with world.sessions() as session:
        CardService(session).delete(world.cards["gone"])
        session.commit()
        assert (
            session.scalars(
                select(CardConnection).where(CardConnection.from_card_id == world.cards["start"])
            ).all()
            == []
        )
    world.run_jobs()
    assert world.graph.links(world.project, [world.cards["start"]]) == []


def test_several_workers_write_cards_with_the_same_topic(world) -> None:
    world.save("start", topics=["Login"])
    others = [world.save(f"card {n}", topics=["Login"], to=["start"]) for n in range(40)]
    world.run_jobs()
    world.graph.remove_project(world.project)

    with ThreadPoolExecutor(4) as pool:
        jobs = [{"card_id": str(card_id)} for card_id in world.cards.values()]
        list(pool.map(handlers.graph_card_job, jobs))
    assert len(world.graph.links(world.project, [world.cards["start"]])) == len(others)
    assert set(world.graph.sharing(world.project, world.cards["start"])) == set(others)


# --- Build again ---


def test_the_graph_can_be_built_again(world, monkeypatch) -> None:
    monkeypatch.setattr(card_service, "_REBUILD_STEP", 2)
    for name in "abcde":
        world.save(name)
    world.save("start", to=list("abcde"))
    world.run_jobs()

    def everything():
        ids = list(world.cards.values())
        return set(world.graph.links(world.project, ids)), set(
            world.graph.item_ids(world.project, None, 100)
        )

    before = everything()
    assert len(before[1]) == 6
    world.graph.remove_project(world.project)
    assert everything() == (set(), set())

    leftover = Card(id=uuid4(), project_id=world.project, kind="ticket", source="jira")
    leftover.people, leftover.topics, leftover.place = [], [], None
    world.graph.write(leftover, [])
    with world.sessions() as session:
        CardService(session).rebuild_graph(world.project)
    world.run_jobs()
    assert everything() == before


def test_a_deleted_project_leaves_the_graph(world, tmp_path, monkeypatch) -> None:
    from engine.storage.local import LocalDiskStorage

    monkeypatch.setattr(handlers, "get_file_storage", lambda: LocalDiskStorage(str(tmp_path)))
    world.save("a", topics=["Login"])
    world.save("other", project=world.other_project)
    world.run_jobs()
    payload = {"project_id": str(world.project)}
    handlers.delete_project_files_job(payload)
    assert world.graph.item_ids(world.project, None, 10), "the project still exists"
    with world.sessions() as session:
        session.execute(delete(Project).where(Project.id == world.project))
        session.commit()
    handlers.delete_project_files_job(payload)
    assert world.graph.item_ids(world.project, None, 10) == []
    assert world.graph.item_ids(world.other_project, None, 10) == [world.cards["other"]]


def test_the_jobs_are_registered() -> None:
    assert {"graph_card_job", "rebuild_graph_job"} <= set(TASKS)
