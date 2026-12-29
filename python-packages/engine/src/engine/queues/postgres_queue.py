import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from engine.db import get_sessionmaker
from engine.logging import bind_trace_context, clear_trace_context, trace_context_from_dict
from engine.models import Job
from engine.queues.base import new_job
from engine.queues.runner import StartedJob, run_started
from engine.repositories import JobRepository

log = logging.getLogger(__name__)

_REPORT_SECONDS = 15
_LOOK_SECONDS = 1


class PostgresQueue:
    """Jobs wait in the `jobs` table, which any number of workers share."""

    # A running job reports itself more often. After this, another worker takes the job.
    lost_after = timedelta(minutes=1)

    def enqueue(self, task_name: str, payload: dict[str, Any]) -> None:
        with get_sessionmaker()() as session:
            self.enqueue_with(session, task_name, payload)
            session.commit()

    def enqueue_with(self, session: Session, task_name: str, payload: dict[str, Any]) -> None:
        JobRepository(session).add(new_job(task_name, payload))

    def try_again(self, session: Session, job: Job, *, tries: int) -> None:
        JobRepository(session).start_over(job, tries=tries)

    def send_forgotten(self) -> None:
        """Nothing to send, because workers read the table."""

    def run_worker(self) -> None:
        log.info("worker started, looking for jobs")
        while True:
            try:
                found = self.run_next()
            except SQLAlchemyError:
                log.exception("the database is not available")
                time.sleep(5)
                continue
            if not found:
                time.sleep(_LOOK_SECONDS)

    def run_next(self, lost_after: timedelta = lost_after) -> bool:
        """Run one job. False when none waits."""
        with get_sessionmaker()() as session:
            row = JobRepository(session).take_next(lost_after=lost_after)
            if row is None:
                return False
            job = StartedJob(row.id, row.task, row.payload, row.tries, row.last_error)
            trace_context = row.trace_context
            session.commit()
        try:
            bind_trace_context(trace_context_from_dict(trace_context))
            with _reporting(job.id):
                run_started(job)
        finally:
            clear_trace_context()
        return True


@contextmanager
def _reporting(job_id: str) -> Iterator[None]:
    done = threading.Event()

    def report() -> None:
        while not done.wait(_REPORT_SECONDS):
            try:
                with get_sessionmaker()() as session:
                    JobRepository(session).keep_alive(job_id)
                    session.commit()
            except SQLAlchemyError:
                log.warning("could not report the running job %s", job_id)

    thread = threading.Thread(target=report, name="job-report", daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()
