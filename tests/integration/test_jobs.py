"""Background jobs on PostgreSQL: tries, giving up, workers that stop, and Pub/Sub."""

from __future__ import annotations

import json
import threading
import time
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, delete, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from engine.models import File, Job, Project, Store, StoreFile, User
from engine.queues import postgres_queue, pubsub_queue, runner
from engine.queues.base import TASKS
from engine.queues.postgres_queue import PostgresQueue
from engine.queues.pubsub_queue import PubSubQueue


@pytest.fixture
def sessions(database_url, monkeypatch):
    engine = create_engine(database_url)
    factory = sessionmaker(engine)
    for module in (runner, postgres_queue, pubsub_queue):
        monkeypatch.setattr(module, "get_sessionmaker", lambda: factory)
    yield factory
    with factory() as session:
        session.execute(delete(Job))
        session.commit()
    engine.dispose()


@pytest.fixture
def ran(monkeypatch):
    """Payloads of the jobs that ran. A payload with `error` fails."""
    payloads = []

    def handler(payload):
        payloads.append(payload)
        if "error" in payload:
            raise RuntimeError(payload["error"])

    for task in ("test_job", "ingest_job"):
        monkeypatch.setitem(TASKS, task, handler)
    return payloads


@pytest.fixture
def pubsub(sessions, monkeypatch):
    """A queue whose messages end up in `sent`. With `down` it cannot publish."""
    queue = PubSubQueue("project", "topic")
    queue.sent, queue.down = [], False

    def publish(message):
        if queue.down:
            raise TimeoutError("Pub/Sub does not answer")
        queue.sent.append(message)

    monkeypatch.setattr(queue, "_publish", publish)
    return queue


def _jobs(sessions) -> list[Job]:
    with sessions() as session:
        return list(session.scalars(select(Job).order_by(Job.created_at)))


def _change(sessions, **values) -> None:
    with sessions() as session:
        session.execute(update(Job).values(**values))
        session.commit()


# The rule for failing jobs


def test_a_finished_job_leaves_no_row(sessions, ran) -> None:
    assert runner.run_delivered(uuid4().hex, "test_job", {})

    assert ran == [{}]
    assert _jobs(sessions) == []


def test_a_failing_job_is_given_up_after_its_tries(sessions, ran, caplog) -> None:
    job_id, payload = uuid4().hex, {"error": "no answer"}

    done = [runner.run_delivered(job_id, "test_job", payload) for _ in range(runner.MAX_TRIES)]

    assert done == [False] * (runner.MAX_TRIES - 1) + [True]
    assert runner.GAVE_UP in caplog.text
    (row,) = _jobs(sessions)
    assert row.failed_at is not None
    assert row.last_error == "RuntimeError: no answer"
    # A late delivery does not start it again.
    assert runner.run_delivered(job_id, "test_job", payload)
    assert len(ran) == runner.MAX_TRIES


def test_a_job_that_always_ends_the_worker_is_given_up(sessions, monkeypatch) -> None:
    class Killed(BaseException):
        pass

    def crash(payload):
        raise Killed

    monkeypatch.setitem(TASKS, "test_job", crash)
    job_id = uuid4().hex
    for _ in range(runner.MAX_TRIES):
        with pytest.raises(Killed):
            runner.run_delivered(job_id, "test_job", {})

    assert runner.run_delivered(job_id, "test_job", {})
    assert _jobs(sessions)[0].last_error == "The worker stopped during the job"


@pytest.mark.parametrize(("status", "after"), [("in_progress", "failed"), ("completed",) * 2])
def test_giving_up_fails_only_a_file_in_progress(sessions, ran, status, after) -> None:
    with sessions() as session:
        user = User(email=f"{uuid4().hex}@example.com", name="Jobs")
        session.add(user)
        session.flush()
        project = Project(name="Jobs", slug=uuid4().hex, created_by_user_id=user.id)
        session.add(project)
        session.flush()
        store = Store(project_id=project.id, name="default", embedding_dim=3, is_default=True)
        file = File(
            project_id=project.id,
            filename="a.pdf",
            mime_type="application/pdf",
            byte_size=1,
            sha256=uuid4().hex,
            storage_key=uuid4().hex,
        )
        session.add_all([store, file])
        session.flush()
        row = StoreFile(project_id=project.id, store_id=store.id, file_id=file.id, status=status)
        session.add(row)
        session.commit()
        store_file_id = row.id

    payload = {"store_file_id": str(store_file_id), "error": "no answer"}
    job_id = uuid4().hex
    for _ in range(runner.MAX_TRIES):
        runner.run_delivered(job_id, "ingest_job", payload)

    with sessions() as session:
        found = session.scalar(select(StoreFile.status).where(StoreFile.id == store_file_id))
    assert found == after


def test_a_missing_database_is_not_a_try(sessions, ran, monkeypatch) -> None:
    def no_database():
        raise OperationalError(None, None, Exception("down"))

    monkeypatch.setattr(runner, "get_sessionmaker", lambda: no_database)

    assert not runner.run_delivered(uuid4().hex, "test_job", {})
    assert ran == []


# Workers that take jobs from the table


def test_a_job_exists_only_with_the_change_it_belongs_to(sessions, ran) -> None:
    queue = PostgresQueue()
    with sessions() as session:
        queue.enqueue_with(session, "test_job", {"number": 1})
        session.flush()
        assert not queue.run_next()
        session.rollback()
        queue.enqueue_with(session, "test_job", {"number": 2})
        session.commit()

    assert queue.run_next()
    assert not queue.run_next()
    assert ran == [{"number": 2}]


def test_workers_share_the_jobs(sessions, ran) -> None:
    for number in range(40):
        PostgresQueue().enqueue("test_job", {"number": number})

    def work():
        queue = PostgresQueue()
        while queue.run_next():
            pass

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(payload["number"] for payload in ran) == list(range(40))
    assert _jobs(sessions) == []


def test_another_worker_takes_the_job_of_a_stopped_one(sessions, ran, monkeypatch) -> None:
    queue = PostgresQueue()
    queue.enqueue("test_job", {"number": 1})
    # The worker stops right after it took the job.
    monkeypatch.setattr(postgres_queue, "run_started", lambda job: None)
    assert queue.run_next()
    monkeypatch.undo()
    monkeypatch.setattr(postgres_queue, "get_sessionmaker", lambda: sessions)
    monkeypatch.setattr(runner, "get_sessionmaker", lambda: sessions)
    monkeypatch.setitem(TASKS, "test_job", ran.append)

    assert not queue.run_next()
    _change(sessions, alive_at=func.now() - timedelta(seconds=61))
    assert queue.run_next()
    assert ran == [{"number": 1}]


def test_a_long_job_is_not_taken_while_it_runs(sessions, monkeypatch) -> None:
    started, runs = threading.Event(), []

    def slow(payload):
        runs.append(payload)
        started.set()
        time.sleep(1.5)

    monkeypatch.setitem(TASKS, "test_job", slow)
    monkeypatch.setattr(postgres_queue, "_REPORT_SECONDS", 0.05)
    queue = PostgresQueue()
    queue.enqueue("test_job", {})
    thread = threading.Thread(target=queue.run_next)
    thread.start()
    assert started.wait(5)
    while thread.is_alive():
        queue.run_next(lost_after=timedelta(seconds=1))
        time.sleep(0.01)

    assert len(runs) == 1


def test_a_failed_job_waits_longer_each_time(sessions, ran) -> None:
    queue, pauses = PostgresQueue(), []
    queue.enqueue("test_job", {"error": "no answer"})

    for _ in range(runner.MAX_TRIES - 1):
        assert queue.run_next()
        assert not queue.run_next()
        with sessions() as session:
            pauses.append(
                session.scalar(select(func.round(func.extract("epoch", Job.run_at - func.now()))))
            )
        _change(sessions, run_at=func.now())
    assert queue.run_next()

    assert pauses == [10, 20, 40, 80, 160, 320, 600]
    assert _jobs(sessions)[0].failed_at is not None
    assert not queue.run_next()


# Pub/Sub


def test_the_message_goes_out_after_the_commit(sessions, pubsub, ran) -> None:
    with sessions() as session:
        pubsub.enqueue_with(session, "test_job", {"number": 1})
        session.flush()
        assert pubsub.sent == []
        session.commit()
        # Nothing is sent twice.
        session.execute(select(1))
        session.commit()

    (message,), (row,) = pubsub.sent, _jobs(sessions)
    assert (message["id"], message["task"], message["payload"]) == (
        row.id,
        "test_job",
        {"number": 1},
    )
    assert json.dumps(message)
    assert row.sent_at is not None and row.tries == 0
    assert runner.run_delivered(message["id"], message["task"], message["payload"])
    assert _jobs(sessions) == []


def test_an_undone_change_sends_nothing(sessions, pubsub) -> None:
    with sessions() as session:
        pubsub.enqueue_with(session, "test_job", {"number": 1})
        session.rollback()
        with session.begin_nested() as savepoint:
            pubsub.enqueue_with(session, "test_job", {"number": 2})
            savepoint.rollback()
        with session.begin_nested():
            pubsub.enqueue_with(session, "test_job", {"number": 3})
        assert pubsub.sent == []
        session.commit()

    assert [message["payload"] for message in pubsub.sent] == [{"number": 3}]


def test_a_forgotten_job_is_sent_by_the_regular_check(sessions, pubsub, caplog) -> None:
    pubsub.down = True
    with sessions() as session:
        pubsub.enqueue_with(session, "test_job", {"number": 1})
        # The change itself is saved.
        session.commit()
    assert "could not be sent now" in caplog.text
    pubsub.down = False

    pubsub.send_forgotten()
    assert pubsub.sent == []
    _change(sessions, created_at=func.now() - timedelta(minutes=6))
    pubsub.send_forgotten()
    pubsub.send_forgotten()

    assert [message["payload"] for message in pubsub.sent] == [{"number": 1}]
