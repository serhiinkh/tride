from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.models import Job
from engine.queues import get_queue
from engine.queues.runner import CRASHED, PROJECT_TASKS
from engine.readers import all_files
from engine.repositories import (
    ConnectedSourceRepository,
    FileRepository,
    JobRepository,
    ProjectRepository,
    StoreFileRepository,
)

_SHOWN = 20
# A worker that runs takes a job within seconds.
_WORKER_MISSING_AFTER = timedelta(minutes=2)

Reason = Literal["worker_stopped", "no_answer", "other"]


@dataclass(frozen=True)
class FailedJob:
    id: str
    task: str
    project_name: str | None
    tries: int
    failed_at: datetime
    reason: Reason


@dataclass(frozen=True)
class SystemStatus:
    commit: str | None
    local_changes: bool
    waiting: int
    running: int
    longest_wait_seconds: int
    worker_missing: bool
    failed_count: int
    failed: list[FailedJob]


class SystemStatusService:
    """For administrators. They may not see every file, so nothing here names one."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._jobs = JobRepository(session)
        self._files = FileRepository(session)
        self._store_files = StoreFileRepository(session)
        self._sources = ConnectedSourceRepository(session)
        self._projects = ProjectRepository(session)
        self._queue = get_queue()

    def get(self) -> SystemStatus:
        counts = self._jobs.counts(lost_after=self._queue.lost_after, ignore_failed=PROJECT_TASKS)
        wait = counts.longest_wait or timedelta()
        commit, changed, _ = get_settings().tride_commit.partition("-dirty")
        return SystemStatus(
            commit=commit or None,
            local_changes=bool(changed),
            waiting=counts.waiting,
            running=counts.running,
            longest_wait_seconds=int(wait.total_seconds()),
            worker_missing=not counts.running
            and wait > max(_WORKER_MISSING_AFTER, self._queue.lost_after),
            failed_count=counts.failed,
            failed=[
                FailedJob(
                    id=job.id,
                    task=job.task,
                    project_name=self._project_name(job),
                    tries=job.tries,
                    failed_at=job.failed_at,
                    reason=_reason(job.last_error or ""),
                )
                for job in self._jobs.list_failed(ignore=PROJECT_TASKS, limit=_SHOWN)
            ],
        )

    def _project_name(self, job: Job) -> str | None:
        with all_files(self._session):
            project_id = self._project_id(job.payload)
            project = self._projects.get(project_id) if project_id else None
        return project.name if project else None

    def _project_id(self, payload: dict) -> UUID | None:
        if "project_id" in payload:
            return UUID(payload["project_id"])
        for key, repository in (
            ("store_file_id", self._store_files),
            ("file_id", self._files),
            ("connected_source_id", self._sources),
        ):
            if key in payload:
                row = repository.get_by_id(UUID(payload[key]))
                return row.project_id if row else None
        return None


def _reason(error: str) -> Reason:
    if error == CRASHED:
        return "worker_stopped"
    # Such as ReadTimeout, ConnectError or ConnectionError.
    kind = error.partition(":")[0]
    silent = any(name in kind for name in ("Timeout", "ConnectError", "ConnectionError"))
    return "no_answer" if silent else "other"
