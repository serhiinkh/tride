"""When connected folders are synced again without anyone asking."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from engine.repositories.connected_source_repository import (
    INTERRUPTED_SYNC_AFTER,
    ConnectedSourceRepository,
)
from engine.services.connected_source_service import ConnectedSourceService
from worker import main as worker


class _Stop(BaseException):
    pass


def _run_scheduler(monkeypatch, *, interval_minutes: int, enqueue) -> list[int]:
    """Run the loop in this thread until its third wait, and return the waits."""
    waits: list[int] = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 3:
            raise _Stop

    class InlineThread:
        def __init__(self, *, target, **_):
            self.start = target

    settings = SimpleNamespace(google_drive_sync_interval_minutes=interval_minutes)
    monkeypatch.setattr(worker, "get_settings", lambda: settings)
    monkeypatch.setattr(worker.time, "sleep", sleep)
    monkeypatch.setattr(worker.threading, "Thread", InlineThread)
    with pytest.raises(_Stop):
        worker._start_connected_source_scheduler(SimpleNamespace(enqueue=enqueue))
    return waits


@pytest.mark.parametrize(("interval", "wait"), [(360, 1800), (3, 180), (0, 60)])
def test_worker_checks_more_often_than_folders_sync(monkeypatch, interval, wait) -> None:
    jobs = []

    waits = _run_scheduler(
        monkeypatch, interval_minutes=interval, enqueue=lambda *job: jobs.append(job)
    )

    assert waits == [wait] * 3
    assert jobs == [("connected_sources_due_job", {"include_failed": True})] * 3


def test_worker_keeps_checking_when_the_queue_is_down(monkeypatch) -> None:
    def enqueue(*_):
        raise ConnectionError("redis is down")

    assert len(_run_scheduler(monkeypatch, interval_minutes=360, enqueue=enqueue)) == 3


@pytest.mark.parametrize(
    ("include_failed", "statuses"), [(False, ["active"]), (True, ["active", "error"])]
)
def test_due_folders_include_failed_ones_only_when_asked(include_failed, statuses) -> None:
    queries = []
    session = SimpleNamespace(
        execute=lambda q: queries.append(q) or SimpleNamespace(scalars=lambda: [])
    )

    ConnectedSourceRepository(session).list_due(
        datetime.now(timezone.utc), include_failed=include_failed
    )

    assert statuses in queries[0].compile().params.values()


def test_folder_syncs_once_per_interval() -> None:
    source = SimpleNamespace(id=uuid4(), next_sync_at=datetime.now(timezone.utc))
    jobs = []
    service = ConnectedSourceService.__new__(ConnectedSourceService)
    service._apps = SimpleNamespace(google_drive_is_on=lambda: True)
    service._session = SimpleNamespace(commit=lambda: None)
    service._queue = SimpleNamespace(enqueue=lambda *job: jobs.append(job))
    service._sources = SimpleNamespace(
        list_paused_with_access=lambda: [],
        list_access_due=lambda now: [],
        list_due=lambda now, include_failed: [source] if source.next_sync_at <= now else [],
    )

    assert [service.enqueue_due_sources() for _ in range(3)] == [1, 0, 0]

    source.next_sync_at -= timedelta(minutes=service._sync_interval().total_seconds() / 60 + 1)
    assert service.enqueue_due_sources() == 1
    assert len(jobs) == 2


@pytest.mark.parametrize("include_failed", [False, True])
def test_interrupted_syncs_are_due_whatever_their_next_sync_time(include_failed) -> None:
    queries = []
    session = SimpleNamespace(
        execute=lambda q: queries.append(q) or SimpleNamespace(scalars=lambda: [])
    )
    now = datetime.now(timezone.utc)

    ConnectedSourceRepository(session).list_due(now, include_failed=include_failed)

    interrupted = queries[0].whereclause.clauses[1].compile()
    assert "next_sync_at" not in str(interrupted)
    assert set(interrupted.params.values()) == {"syncing", now - INTERRUPTED_SYNC_AFTER}


def test_interrupted_sync_is_queued_once_per_wait() -> None:
    stale = datetime.now(timezone.utc) - INTERRUPTED_SYNC_AFTER
    source = SimpleNamespace(id=uuid4(), next_sync_at=None, updated_at=stale)
    jobs = []
    service = ConnectedSourceService.__new__(ConnectedSourceService)
    service._apps = SimpleNamespace(google_drive_is_on=lambda: True)
    service._session = SimpleNamespace(commit=lambda: None)
    service._queue = SimpleNamespace(enqueue=lambda *job: jobs.append(job))
    service._sources = SimpleNamespace(
        list_paused_with_access=lambda: [],
        list_access_due=lambda now: [],
        list_due=lambda now, include_failed: (
            [source] if source.updated_at <= now - INTERRUPTED_SYNC_AFTER else []
        ),
    )

    assert [service.enqueue_due_sources() for _ in range(2)] == [1, 0]
    assert jobs == [("connected_source_sync_job", {"connected_source_id": str(source.id)})]
