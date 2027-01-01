"""One rule for failing jobs, for PostgreSQL and Pub/Sub.

Tride counts the tries itself. The limit of Pub/Sub is approximate, and deliveries refused
because every worker is busy could use it up.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from engine.db import get_sessionmaker
from engine.queues.base import dispatch
from engine.repositories import JobRepository, StoreFileRepository

log = logging.getLogger(__name__)

# With the growing pauses between them, about 20 minutes.
MAX_TRIES = 8
FIRST_PAUSE_SECONDS = 10
LONGEST_PAUSE_SECONDS = 600

# The Google Cloud alert looks for this text, see `infra/terraform/environments/dev/alerts.tf`.
GAVE_UP = "background job given up"

FILE_TASKS = {"ingest_job", "retry_ingest_job", "embed_batch_job"}
# The person who connected the folder has to fix these, and sees the error in the project. An
# administrator may have no access to it, so they get no alert and no line in the status.
PROJECT_TASKS = [
    "connected_source_sync_job",
    "connected_source_access_job",
    "connected_source_changes_job",
    "jira_source_sync_job",
]
CRASHED = "The worker stopped during the job"


@dataclass(frozen=True)
class StartedJob:
    id: str
    task: str
    payload: dict[str, Any]
    # This one included.
    tries: int
    last_error: str | None = None


def run_delivered(job_id: str, task: str, payload: dict[str, Any]) -> bool:
    """Run a job from Pub/Sub. False asks Pub/Sub to deliver it again."""
    try:
        with get_sessionmaker()() as session:
            row = JobRepository(session).start(job_id, task, payload)
            given_up = row.failed_at is not None
            job = StartedJob(job_id, task, payload, row.tries, row.last_error)
            session.commit()
    except SQLAlchemyError:
        # Says nothing about the job, so it is not counted.
        log.exception("job %s (%s) could not start without the database", job_id, task)
        return False
    return given_up or run_started(job)


def run_started(job: StartedJob) -> bool:
    """Run a job whose try is counted already. True when it needs no other try, because it is
    done or was given up."""
    if job.tries > MAX_TRIES:
        # The last try started and never came back.
        _give_up(job, job.last_error or CRASHED)
        return True
    try:
        dispatch(job.task, job.payload)
    except Exception as e:  # noqa: BLE001 — any error means another try
        log.exception("job %s (%s) failed, try %d of %d", job.id, job.task, job.tries, MAX_TRIES)
        error = _describe(e)
        if job.tries >= MAX_TRIES:
            _give_up(job, error)
            return True
        seconds = min(FIRST_PAUSE_SECONDS * 2 ** (job.tries - 1), LONGEST_PAUSE_SECONDS)
        _save(job, lambda jobs: jobs.try_later(job.id, error, timedelta(seconds=seconds)))
        return False
    _save(job, lambda jobs: jobs.finish(job.id, job.task, job.payload))
    return True


def _describe(error: Exception) -> str:
    # The text of a database error can contain what was being saved.
    if isinstance(error, SQLAlchemyError):
        return type(error).__name__
    return f"{type(error).__name__}: {error}"[:500]


def _give_up(job: StartedJob, error: str) -> None:
    if job.task in PROJECT_TASKS:
        log.warning("%s (%s) stopped after %d tries", job.task, job.id, MAX_TRIES)
    else:
        log.error("%s: %s (%s) after %d tries", GAVE_UP, job.task, job.id, MAX_TRIES)
    _save(job, lambda jobs: jobs.give_up(job.id, job.task, job.payload, error))
    if job.task in FILE_TASKS and "store_file_id" in job.payload:
        # Otherwise the file would stay in progress, without a way to retry it.
        try:
            with get_sessionmaker()() as session:
                StoreFileRepository(session).fail_if_in_progress(
                    UUID(job.payload["store_file_id"]), "processing failed several times"
                )
                session.commit()
        except (SQLAlchemyError, ValueError):
            log.exception("file of job %s could not be marked as failed", job.id)


def _save(job: StartedJob, change) -> None:
    try:
        with get_sessionmaker()() as session:
            change(JobRepository(session))
            session.commit()
    except SQLAlchemyError:
        # The job then looks like one of a stopped worker, and is tried again.
        log.exception("the state of job %s could not be saved", job.id)
