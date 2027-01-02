"""Changing the embedding model without adding the documents again."""

from __future__ import annotations

import threading
import zlib
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import sessionmaker

from api.services import search_service
from api.services.search_service import SearchService
from engine.config import Settings
from engine.models import (
    Card,
    Chunk,
    ChunkVector,
    EmbeddingState,
    File,
    Job,
    Project,
    Store,
    StoreFile,
    TicketChunk,
    User,
)
from engine.queues import postgres_queue, runner
from engine.queues.base import TASKS
from engine.queues.postgres_queue import PostgresQueue
from engine.readers import NOBODY, Reader, read_as
from engine.repositories import (
    ChunkRepository,
    EmbeddingModelChangedError,
    EmbeddingStateRepository,
    TicketTextRepository,
)
from engine.services import (
    EmbeddingChangeError,
    EmbeddingMismatchError,
    EmbeddingStateService,
    IngestionService,
    embedding_state_service,
    ingestion_service,
)
from tests.integration.conftest import new_database

KEYS = {"gemini_api_key": "g", "openai_api_key": "o"}
GEMINI = "gemini-embedding-001"
OPENAI = "text-embedding-3-small"


@pytest.fixture(scope="module")
def engine():
    """A database of its own, because the embedding model is one setting for all of it."""
    with new_database() as url:
        engine = create_engine(url)
        yield engine
        engine.dispose()


class Models:
    """Texts with the same words get close vectors. Each model puts the words elsewhere."""

    def __init__(self) -> None:
        self.embedded: list[tuple[str, str]] = []
        self.broken = False
        self.meanwhile = None

    def get(self, vectors):
        def embed(texts):
            if self.broken:
                raise RuntimeError("model is down")
            self.embedded += [(vectors.model, t) for t in texts]
            if self.meanwhile:
                action, self.meanwhile = self.meanwhile, None
                action()
            return [self._vector(vectors, t) for t in texts]

        return SimpleNamespace(embed=embed)

    def _vector(self, vectors, words):
        vector = [0.001] * vectors.size
        for word in words.lower().split():
            vector[zlib.crc32(f"{vectors.model}{word}".encode()) % vectors.size] += 1
        return vector


class Desk:
    def __init__(self, sessions, models, settings) -> None:
        self.sessions, self.models, self._settings = sessions, models, settings
        with sessions() as session:
            user = User(email=f"{uuid4().hex}@example.com", name="Ada")
            session.add(user)
            session.flush()
            project = Project(name="P", slug=f"p-{uuid4().hex[:8]}", created_by_user_id=user.id)
            session.add(project)
            session.flush()
            store = Store(project_id=project.id, name="S", is_default=True, embedding_dim=768)
            session.add(store)
            session.flush()
            self.user, self.project, self.store = user.id, project.id, store.id
            session.commit()

    def use(self, model: str, **values) -> None:
        """Start Tride with this model in the settings."""
        self._settings.update({**KEYS, "embedding_model": model, **values})
        with self.sessions() as session:
            self.service(session).check()

    def service(self, session) -> EmbeddingStateService:
        return EmbeddingStateService(session, Settings(_env_file=None, **self._settings))

    def call(self, name: str, *args):
        with self.sessions() as session:
            # As in a request of somebody who sees nothing.
            read_as(session, NOBODY)
            return getattr(self.service(session), name)(*args)

    def status(self):
        return self.call("status")

    def add(self, *texts: str, **file) -> UUID:
        """A file whose chunks the worker still has to make searchable."""
        with self.sessions() as session:
            row = File(
                project_id=self.project,
                filename=f"{uuid4().hex}.md",
                mime_type="text/plain",
                byte_size=1,
                sha256=uuid4().hex * 2,
                storage_key=uuid4().hex,
                **{"source_type": "direct_upload", **file},
            )
            session.add(row)
            session.flush()
            attachment = StoreFile(
                project_id=self.project,
                store_id=self.store,
                file_id=row.id,
                status="in_progress",
                pending_chunk_count=len(texts),
            )
            session.add(attachment)
            session.flush()
            session.add_all(
                Chunk(
                    project_id=self.project,
                    store_id=self.store,
                    store_file_id=attachment.id,
                    ordinal=number,
                    content=content,
                )
                for number, content in enumerate(texts)
            )
            session.commit()
            return attachment.id

    def embed(self, attachment: UUID) -> None:
        with self.sessions() as session:
            ids = list(session.scalars(select(Chunk.id).where(Chunk.store_file_id == attachment)))
            IngestionService(session).embed_chunks(attachment, ids)

    def add_ready(self, *texts: str, **file) -> UUID:
        attachment = self.add(*texts, **file)
        self.embed(attachment)
        return attachment

    def add_ticket(self, content: str) -> None:
        with self.sessions() as session:
            vectors = EmbeddingStateRepository(session)
            card = Card(
                project_id=self.project,
                source="jira",
                external_id=uuid4().hex,
                kind="ticket",
                title=content,
                summary="",
                chunk_ids=[],
                format_version=1,
            )
            session.add(card)
            session.flush()
            chunk = TicketChunk(
                project_id=self.project, card_id=card.id, ordinal=0, content=content
            )
            session.add(chunk)
            session.flush()
            used = vectors.active()
            vectors.save(TicketChunk, used, {chunk.id: self.models.get(used).embed([content])[0]})
            session.commit()

    def search(self, query: str, reader: Reader | None = None) -> list[str]:
        """Only what the vectors find, in their order."""
        with self.sessions() as session:
            if reader:
                read_as(session, reader)
            hits = SearchService(session).search(project_id=self.project, query=query, top_k=5)
            found = [hit for hit in hits if hit.vector_rank is not None]
            return [hit.content for hit in sorted(found, key=lambda hit: hit.vector_rank)]

    def tickets(self, query: str) -> list[str]:
        with self.sessions() as session:
            used = EmbeddingStateRepository(session).active()
            [vector] = self.models.get(used).embed([query])
            texts = TicketTextRepository(session)
            ids = texts.nearest(self.project, vector, 5, used)
            content = {chunk.id: chunk.content for chunk in texts.list_chunks(ids)}
            return [content[key] for key in ids]

    def work(self, jobs: int = 50) -> None:
        """Run the jobs that wait."""
        for _ in range(jobs):
            if not PostgresQueue().run_next():
                return

    def jobs(self, task: str) -> list[dict]:
        with self.sessions() as session:
            return list(session.scalars(select(Job.payload).where(Job.task == task)))

    def model_of_search(self) -> str:
        with self.sessions() as session:
            return EmbeddingStateRepository(session).active().model

    def count(self, table) -> int:
        with self.sessions() as session:
            return session.scalar(select(func.count()).select_from(table))


@pytest.fixture
def desk(engine, monkeypatch):
    with engine.begin() as connection:
        connection.execute(
            text("TRUNCATE users, projects, jobs, embedding_state, embedding_sets CASCADE")
        )
    sessions, models, settings = sessionmaker(engine, expire_on_commit=False), Models(), {}
    for module in (runner, postgres_queue):
        monkeypatch.setattr(module, "get_sessionmaker", lambda: sessions)
    for module in (embedding_state_service, ingestion_service):
        monkeypatch.setattr(module, "get_queue", PostgresQueue)
    for module in (embedding_state_service, ingestion_service, search_service):
        monkeypatch.setattr(module, "get_embedding_provider", models.get)
    monkeypatch.setattr(search_service, "get_llm_provider", lambda: None)
    desk = Desk(sessions, models, settings)

    def run(name, *keys):
        def handler(payload):
            with sessions() as session:
                getattr(desk.service(session), name)(*(payload[key] for key in keys))

        return handler

    monkeypatch.setitem(TASKS, "prepare_embeddings_job", run("prepare", "set_id", "step"))
    monkeypatch.setitem(TASKS, "delete_embeddings_job", run("delete_vectors", "set_id"))
    monkeypatch.setitem(TASKS, "summarize_job", lambda payload: None)
    return desk


@pytest.fixture
def filled(desk):
    desk.use(GEMINI)
    desk.add_ready("red apples", "blue whales")
    desk.add_ticket("green tea")
    return desk


# --- At the start ---


def test_the_first_start_records_the_model_and_later_starts_pass(desk) -> None:
    desk.use(GEMINI)
    desk.use(GEMINI)
    assert desk.model_of_search() == GEMINI
    assert desk.status().state == "current"


def test_an_empty_installation_changes_right_away_also_to_another_size(desk) -> None:
    desk.use(GEMINI)
    desk.use("gemini/another")
    assert desk.model_of_search() == "another"
    desk.use(OPENAI)
    assert (desk.model_of_search(), desk.status().state) == (OPENAI, "current")
    desk.add_ready("red apples")
    assert desk.search("red apples") == ["red apples"]
    assert desk.models.embedded[0][0] == OPENAI


def test_another_model_waits_and_nothing_is_sent(filled) -> None:
    sent = len(filled.models.embedded)
    filled.use(OPENAI)
    filled.work()
    status = filled.status()
    assert (status.state, status.model, status.next_model) == ("waiting", GEMINI, OPENAI)
    assert (status.texts, status.ready) == (3, 0)
    assert status.estimated_tokens > 0 and float(status.estimated_cost_usd) > 0
    assert len(filled.models.embedded) == sent
    assert filled.search("whales")[0] == "blue whales"
    assert filled.models.embedded[-1][0] == GEMINI


def test_the_old_provider_has_to_stay(filled) -> None:
    with pytest.raises(EmbeddingMismatchError, match="still uses .* GEMINI_API_KEY"):
        filled.use(OPENAI, gemini_api_key="")
    filled.use(OPENAI)
    filled.call("start")
    filled.work()
    filled.use(OPENAI, gemini_api_key="")


def test_an_unknown_old_provider_is_explained(filled) -> None:
    with filled.sessions() as session:
        session.execute(text("UPDATE embedding_state SET model = 'our-own'"))
        session.execute(text("UPDATE embedding_sets SET model = 'our-own', provider = NULL"))
        session.commit()
    with pytest.raises(EmbeddingMismatchError, match="does not know its provider"):
        filled.use(OPENAI)


def test_a_gateway_still_refuses_another_model(filled) -> None:
    gateway = {
        "llm_gateway": "https://gateway.example.com/v1",
        "llm_gateway_chat_model": "chat",
        "llm_gateway_embedding_model": "alias",
    }
    with pytest.raises(EmbeddingMismatchError, match="accept-embedding-model"):
        filled.use(GEMINI, **gateway)
    with filled.sessions() as session:
        assert filled.service(session).accept_configured_model() == (GEMINI, "alias")
    filled.use(GEMINI, **gateway)


# --- Preparing and changing ---


def test_search_changes_once_every_text_is_ready(filled) -> None:
    filled.use(OPENAI)
    filled.call("start")
    assert filled.status().state == "preparing"
    filled.work()
    status = filled.status()
    assert (status.state, status.model, status.texts) == ("current", OPENAI, 3)
    assert filled.search("whales")[0] == "blue whales"
    assert filled.tickets("tea") == ["green tea"]
    assert filled.models.embedded[-1][0] == OPENAI
    # New files only need the new model.
    filled.add_ready("yellow submarine")
    assert filled.search("submarine")[0] == "yellow submarine"
    assert filled.models.embedded[-2] == (OPENAI, "yellow submarine")


def test_starting_twice_does_the_work_once(filled) -> None:
    filled.use(OPENAI)
    filled.call("start")
    filled.call("start")
    [job] = filled.jobs("prepare_embeddings_job")
    filled.work()
    TASKS["prepare_embeddings_job"](job)
    assert len([m for m, _ in filled.models.embedded if m == OPENAI]) == 3


def test_long_work_is_split_and_a_second_delivery_stops(filled, monkeypatch) -> None:
    ticks = iter(range(0, 10_000, 15))
    monkeypatch.setattr(embedding_state_service, "_clock", lambda: next(ticks))
    monkeypatch.setattr(embedding_state_service, "_AT_ONCE", 1)
    filled.work()
    filled.use(OPENAI)
    filled.call("start")
    [first] = filled.jobs("prepare_embeddings_job")
    filled.work(1)
    [second] = filled.jobs("prepare_embeddings_job")
    assert second["step"] == first["step"] + 1
    assert filled.status().seconds_left is not None
    TASKS["prepare_embeddings_job"](first)
    assert filled.jobs("prepare_embeddings_job") == [second]
    filled.work()
    assert filled.model_of_search() == OPENAI
    assert sorted(t for m, t in filled.models.embedded if m == OPENAI) == [
        "blue whales",
        "green tea",
        "red apples",
    ]


def test_files_that_come_or_go_meanwhile(filled) -> None:
    gone = filled.add_ready("old cheese")
    waiting = filled.add("late pancakes")

    def meanwhile() -> None:
        filled.add_ready("fresh bread")
        with filled.sessions() as session:
            session.execute(text("DELETE FROM store_files WHERE id = :id"), {"id": gone})
            session.commit()

    filled.use(OPENAI)
    filled.call("start")
    filled.models.meanwhile = meanwhile
    filled.work()
    assert filled.model_of_search() == OPENAI
    assert filled.search("bread")[0] == "fresh bread"
    assert "old cheese" not in filled.search("cheese")
    filled.embed(waiting)
    assert filled.search("pancakes")[0] == "late pancakes"
    assert filled.status().ready == filled.status().texts == 5


def test_a_file_that_was_read_with_the_old_model_is_tried_again(filled) -> None:
    late = filled.add("late pancakes")
    filled.use(OPENAI)
    filled.call("start")
    # Search changes while the old model still answers.
    filled.models.meanwhile = filled.work
    with pytest.raises(EmbeddingModelChangedError):
        filled.embed(late)
    filled.embed(late)
    assert filled.search("pancakes")[0] == "late pancakes"


def test_saving_and_changing_wait_for_each_other(filled) -> None:
    filled.use(OPENAI)
    filled.call("start")
    with filled.sessions() as session:
        vectors = EmbeddingStateRepository(session)
        used = vectors.active()
        vectors.hold(used)
        worker = threading.Thread(target=filled.work)
        worker.start()
        worker.join(1)
        assert worker.is_alive() and filled.model_of_search() == GEMINI
        attachment = session.scalar(select(StoreFile))
        chunk = Chunk(
            project_id=filled.project,
            store_id=filled.store,
            store_file_id=attachment.id,
            ordinal=9,
            content="in between",
        )
        ChunkRepository(session).add_and_flush(chunk)
        vectors.save(Chunk, used, {chunk.id: [0.1] * 768})
        session.commit()
    worker.join(20)
    assert filled.model_of_search() == OPENAI
    assert filled.search("between")[0] == "in between"


def test_a_model_that_stops_answering(filled, monkeypatch) -> None:
    monkeypatch.setattr(runner, "MAX_TRIES", 1)
    filled.use(OPENAI)
    filled.call("start")
    filled.models.broken = True
    filled.work()
    assert filled.status().state == "stopped"
    filled.models.broken = False
    assert filled.search("whales")[0] == "blue whales"
    filled.call("start")
    filled.work()
    assert filled.model_of_search() == OPENAI


def test_cancel_keeps_search_and_the_new_vectors(filled, monkeypatch) -> None:
    monkeypatch.setattr(embedding_state_service, "_AT_ONCE", 1)
    filled.use(OPENAI)
    filled.call("start")
    filled.models.meanwhile = lambda: filled.call("cancel")
    filled.work()
    assert filled.model_of_search() == GEMINI
    status = filled.status()
    assert (status.state, status.ready) == ("waiting", 0)
    filled.call("start")
    filled.work()
    assert filled.model_of_search() == OPENAI


# --- Going back and deleting ---


def test_going_back_prepares_only_what_is_new(filled) -> None:
    filled.use(OPENAI)
    filled.call("start")
    filled.work()
    filled.add_ready("yellow submarine")
    filled.models.embedded.clear()
    filled.use(GEMINI)
    assert (filled.status().texts, filled.status().ready) == (4, 3)
    filled.call("start")
    filled.work()
    assert filled.models.embedded == [(GEMINI, "yellow submarine")]
    assert filled.search("submarine")[0] == "yellow submarine"


@pytest.mark.parametrize("back", [False, True])
def test_old_vectors_are_deleted_only_on_request(filled, back) -> None:
    filled.use(OPENAI)
    filled.call("start")
    filled.work()
    if back:
        filled.use(GEMINI)
        filled.call("start")
        filled.work()
    [old] = filled.status().old
    assert (old.model, old.texts, old.deleting) == (OPENAI if back else GEMINI, 3, False)
    filled.call("delete_old", old.id)
    assert filled.status().old[0].deleting
    filled.work()
    assert filled.status().old == []
    assert filled.search("whales")[0] == "blue whales"
    assert filled.count(ChunkVector) == (0 if back else 2)
    with pytest.raises(EmbeddingChangeError):
        filled.call("delete_old", old.id)
    # Deleted vectors are made again.
    filled.use(OPENAI if back else GEMINI)
    filled.call("start")
    filled.work()
    assert filled.search("apples")[0] == "red apples"


def test_vectors_in_use_cannot_be_deleted(filled) -> None:
    with filled.sessions() as session:
        used = EmbeddingStateRepository(session).active().id
    with pytest.raises(EmbeddingChangeError):
        filled.call("delete_old", used)
    with pytest.raises(EmbeddingChangeError, match="already uses"):
        filled.call("start")


def test_an_older_version_still_sees_its_own_model(filled) -> None:
    """Version 0.6.0 reads only this name and the vectors in `chunks`."""
    filled.use(OPENAI)
    filled.call("start")
    filled.work()
    with filled.sessions() as session:
        assert session.scalar(select(EmbeddingState.model)) == GEMINI


# --- Access and speed ---


def test_hidden_files_stay_hidden_with_the_new_model(filled) -> None:
    filled.add_ready("secret whales", source_type="connector")
    filled.use(OPENAI)
    filled.call("start")
    assert filled.status().texts == 4
    filled.work()
    assert "secret whales" in filled.search("whales")
    assert filled.search("whales", NOBODY)[0] == "blue whales"
    assert "secret whales" not in filled.search("whales", NOBODY)


def test_the_new_vectors_have_an_index(filled) -> None:
    filled.use(OPENAI)
    filled.call("start")
    filled.work()
    sent = []

    def remember(connection, cursor, statement, parameters, *_) -> None:
        if "<=>" in statement and "EXPLAIN" not in statement:
            sent.append((statement, parameters))

    with filled.sessions() as session:
        bind = session.get_bind()
        event.listen(bind, "before_cursor_execute", remember)
        try:
            filled.search("whales")
            filled.tickets("tea")
        finally:
            event.remove(bind, "before_cursor_execute", remember)
        # With so few rows PostgreSQL would read them all.
        for name in ("enable_seqscan", "enable_sort", "enable_bitmapscan"):
            session.execute(text(f"SET LOCAL {name} = off"))
        plans = [
            "\n".join(session.connection().exec_driver_sql("EXPLAIN " + s, p).scalars())
            for s, p in sent
        ]
    assert len(plans) == 2
    assert "ix_chunk_vectors_hnsw_1536" in plans[0], plans[0]
    assert "ix_ticket_chunk_vectors_hnsw_1536" in plans[1], plans[1]


def test_deleting_a_project_deletes_its_vectors(filled) -> None:
    filled.use(OPENAI)
    filled.call("start")
    filled.work()
    with filled.sessions() as session:
        session.execute(text("DELETE FROM projects"))
        session.commit()
    assert filled.count(ChunkVector) == 0
