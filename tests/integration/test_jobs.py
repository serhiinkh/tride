"""Background jobs on PostgreSQL: tries, giving up, workers that stop, and Pub/Sub."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from api.services import usage_service
from api.auth.admin import require_admin
from api.main import create_app
from api.services import system_status_service
from engine.config import get_settings
from engine.db import get_session
from engine.models import File, Job, ModelUsage, Project, Store, StoreFile, User
from engine.queues import postgres_queue, pubsub_queue, runner
from engine.queues.base import TASKS
from engine.queues.postgres_queue import PostgresQueue
from engine.queues.pubsub_queue import PubSubQueue
from engine.readers import NOBODY, read_as
from engine.repositories import JobRepository
from engine.services import job_retry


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


def _file(sessions, status) -> UUID:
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
        return row.id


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
    store_file_id = _file(sessions, status)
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


# What administrators see


@pytest.fixture
def admin(sessions, monkeypatch):
    app = create_app()

    def session():
        with sessions() as opened:
            read_as(opened, NOBODY)
            yield opened

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[require_admin] = lambda: None
    monkeypatch.setattr(system_status_service, "get_queue", PostgresQueue)
    return TestClient(app)


def _give_up(sessions, task: str, payload: dict) -> str:
    job_id = uuid4().hex
    for _ in range(runner.MAX_TRIES):
        runner.run_delivered(job_id, task, payload)
    return job_id


def test_admins_see_what_waits_and_what_failed(sessions, ran, admin, monkeypatch) -> None:
    store_file_id = _file(sessions, "in_progress")
    secret = {"store_file_id": str(store_file_id), "error": "salaries.pdf is broken"}
    _give_up(sessions, "ingest_job", secret)
    PostgresQueue().enqueue("test_job", {})
    PostgresQueue().enqueue("test_job", {})
    monkeypatch.setattr(postgres_queue, "run_started", lambda job: None)
    assert PostgresQueue().run_next()

    response = admin.get("/v1/admin/system")

    assert "salaries" not in response.text
    jobs = response.json()
    assert (jobs["waiting"], jobs["running"], jobs["failed_count"]) == (1, 1, 1)
    (failed,) = jobs["failed"]
    assert (failed["project_name"], failed["tries"], failed["reason"]) == ("Jobs", 8, "other")
    assert jobs["worker_missing"] is False


def test_a_missing_worker_shows_after_a_while(sessions, admin) -> None:
    PostgresQueue().enqueue("test_job", {})
    assert admin.get("/v1/admin/system").json()["worker_missing"] is False

    _change(sessions, run_at=func.now() - timedelta(minutes=3))
    jobs = admin.get("/v1/admin/system").json()

    assert jobs["worker_missing"] is True
    assert 180 <= jobs["longest_wait_seconds"] < 200


def test_a_failure_disappears_once_the_same_work_is_done(sessions, ran, monkeypatch) -> None:
    payload = {"error": "Google does not answer"}
    _give_up(sessions, "test_job", payload)
    _give_up(sessions, "test_job", payload)
    _give_up(sessions, "test_job", {"error": "other work"})
    assert len(_jobs(sessions)) == 2

    monkeypatch.setitem(TASKS, "test_job", lambda payload: None)
    runner.run_delivered(uuid4().hex, "test_job", payload)

    assert [job.payload for job in _jobs(sessions)] == [{"error": "other work"}]


def test_a_failed_drive_sync_stays_in_its_project(sessions, admin, monkeypatch, caplog) -> None:
    def fail(payload):
        raise RuntimeError("access expired")

    monkeypatch.setitem(TASKS, "connected_source_sync_job", fail)
    _give_up(sessions, "connected_source_sync_job", {"connected_source_id": str(uuid4())})

    status = admin.get("/v1/admin/system").json()

    assert (status["failed_count"], status["failed"]) == (0, [])
    assert runner.GAVE_UP not in caplog.text


def test_a_model_that_keeps_failing_is_reported(sessions, admin, monkeypatch) -> None:
    start = datetime.now(timezone.utc) + timedelta(days=1)  # Newer than rows of other tests.

    def requests(*results, kind="generation", provider="gemini") -> dict | None:
        nonlocal start
        with sessions() as session:
            for status, code in results:
                start += timedelta(seconds=1)
                session.add(
                    ModelUsage(
                        operation="chat",
                        provider=provider,
                        model="model-a",
                        route="direct",
                        kind=kind,
                        started_at=start,
                        duration_ms=1,
                        status=status,
                        error_status=code,
                    )
                )
            session.commit()
        models = admin.get("/v1/admin/models").json()
        return next((model for model in models if model["kind"] == kind), None)

    try:
        assert not requests(("success", None), ("error", 500), ("error", 402))["failing"]
        # A person who stops an answer says nothing about the model.
        failing = requests(("error", 402), ("cancelled", None))
        assert (failing["failing"], failing["failures"], failing["reason"]) == (True, 3, "limit")
        assert failing["model"] == "model-a"
        assert requests(("error", 401))["reason"] == "access"
        assert not requests(("success", None), kind="embedding")["failing"]
        working = requests(("success", None))
        assert (working["failing"], working["reason"]) == (False, None)

        # The warning about the preview is only for Google Cloud, and only while it is used.
        monkeypatch.setattr(usage_service, "get_decision_provider", lambda: object())
        assert not requests(("success", None), kind="decision")["no_residency"]
        on_cloud = requests(("success", None), kind="decision", provider="vertex_ai")
        assert on_cloud["no_residency"]
        assert not requests(("success", None), provider="vertex_ai")["no_residency"]
        monkeypatch.setattr(usage_service, "get_decision_provider", lambda: None)
        assert requests(("success", None), kind="decision", provider="vertex_ai") is None
    finally:
        with sessions() as session:
            session.execute(delete(ModelUsage).where(ModelUsage.model == "model-a"))
            session.commit()


@pytest.mark.parametrize(
    ("saved", "commit", "local_changes"),
    [("", None, False), ("abc123", "abc123", False), ("abc123-dirty", "abc123", True)],
)
def test_admins_see_which_code_runs(admin, monkeypatch, saved, commit, local_changes) -> None:
    monkeypatch.setattr(get_settings(), "tride_commit", saved)

    status = admin.get("/v1/admin/system").json()

    assert (status["commit"], status["local_changes"]) == (commit, local_changes)


def test_only_admins_see_the_status() -> None:
    assert TestClient(create_app()).get("/v1/admin/system").status_code == 401


# Another try each day


def _day_later(sessions, days: int = 1) -> None:
    pause = timedelta(days=days, minutes=1)
    _change(sessions, failed_at=Job.failed_at - pause, created_at=Job.created_at - pause)


def test_deletions_are_tried_once_more_every_day(sessions, monkeypatch) -> None:
    monkeypatch.setattr(job_retry, "get_queue", PostgresQueue)
    runs = []

    def fail(payload):
        runs.append(payload)
        raise RuntimeError("storage is down")

    monkeypatch.setitem(TASKS, "delete_project_files_job", fail)
    _give_up(sessions, "delete_project_files_job", {"project_id": "p"})
    runs.clear()

    def check() -> int:
        with sessions() as session:
            return job_retry.retry_failed_jobs(session)

    assert check() == 0
    for _ in range(2):
        _day_later(sessions, days=20)
        assert check() == 1
        assert PostgresQueue().run_next()
        assert not PostgresQueue().run_next()
    assert len(runs) == 2

    monkeypatch.setitem(TASKS, "delete_project_files_job", runs.append)
    _day_later(sessions)
    assert check() == 1
    assert PostgresQueue().run_next()
    assert _jobs(sessions) == []


def test_a_job_that_ended_the_worker_gets_its_daily_try(sessions, ran, monkeypatch) -> None:
    monkeypatch.setattr(job_retry, "get_queue", PostgresQueue)
    monkeypatch.setitem(TASKS, "summarize_job", ran.append)
    PostgresQueue().enqueue("summarize_job", {})
    _change(sessions, tries=runner.MAX_TRIES + 1, failed_at=func.now(), last_error=runner.CRASHED)
    _day_later(sessions)

    with sessions() as session:
        assert job_retry.retry_failed_jobs(session) == 1

    assert PostgresQueue().run_next()
    assert ran == [{}]


def test_other_failures_are_not_repeated_and_are_forgotten(sessions, ran, monkeypatch) -> None:
    monkeypatch.setattr(job_retry, "get_queue", PostgresQueue)
    monkeypatch.setitem(TASKS, "summarize_job", TASKS["test_job"])
    _give_up(sessions, "ingest_job", {"store_file_id": str(uuid4()), "error": "broken"})
    _give_up(sessions, "summarize_job", {"error": "no answer"})
    _day_later(sessions, days=8)

    with sessions() as session:
        assert job_retry.retry_failed_jobs(session) == 0
    assert len(_jobs(sessions)) == 2

    _day_later(sessions, days=23)
    with sessions() as session:
        job_retry.retry_failed_jobs(session)
    assert _jobs(sessions) == []


def test_the_daily_try_on_google_cloud_sends_the_job(sessions, ran, pubsub, monkeypatch) -> None:
    monkeypatch.setattr(job_retry, "get_queue", lambda: pubsub)
    monkeypatch.setitem(TASKS, "summarize_job", TASKS["test_job"])
    job_id = _give_up(sessions, "summarize_job", {"error": "no answer"})
    _day_later(sessions)

    with sessions() as session:
        job_retry.retry_failed_jobs(session)

    assert [message["id"] for message in pubsub.sent] == [job_id]


def test_retrying_a_file_clears_its_failures(sessions, ran) -> None:
    store_file_id = _file(sessions, "in_progress")
    _give_up(sessions, "ingest_job", {"store_file_id": str(store_file_id), "error": "broken"})
    _give_up(sessions, "test_job", {"error": "other work"})

    with sessions() as session:
        JobRepository(session).forget_failed_file(store_file_id)
        session.commit()

    assert [job.task for job in _jobs(sessions)] == ["test_job"]
