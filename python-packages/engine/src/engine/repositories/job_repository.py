from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import cast, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.orm import Session

from engine.models import Job


@dataclass(frozen=True)
class JobCounts:
    waiting: int
    running: int
    failed: int
    # Since the job that waits longest could have started.
    longest_wait: timedelta | None


class JobRepository:
    """All times are those of the database, so the clocks of the workers do not matter."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, job: Job) -> None:
        self._s.add(job)

    def take_next(self, *, lost_after: timedelta) -> Job | None:
        """Start the job that waits longest, also one whose worker stopped. Workers skip a row
        that another one is taking, so they never wait for each other."""
        job = self._s.scalar(
            select(Job)
            .where(
                Job.failed_at.is_(None),
                Job.run_at <= func.now(),
                or_(Job.alive_at.is_(None), Job.alive_at < func.now() - lost_after),
            )
            .order_by(Job.run_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is not None:
            job.tries += 1
            job.alive_at = func.now()
            self._s.flush()
        return job

    def start(self, job_id: str, task: str, payload: dict[str, Any]) -> Job:
        """Count one more try of a job that Pub/Sub delivered, unless it was given up already."""
        self._s.execute(
            insert(Job)
            .values(
                id=job_id,
                task=task,
                payload=payload,
                tries=1,
                sent_at=func.now(),
                alive_at=func.now(),
            )
            .on_conflict_do_update(
                index_elements=[Job.id],
                set_={"tries": Job.tries + 1, "sent_at": func.now(), "alive_at": func.now()},
                where=Job.failed_at.is_(None),
            )
        )
        return self._s.get_one(Job, job_id, populate_existing=True)

    def keep_alive(self, job_id: str) -> None:
        self._update([job_id], alive_at=func.now())

    def try_later(self, job_id: str, error: str, pause: timedelta) -> None:
        self._update([job_id], last_error=error, run_at=func.now() + pause, alive_at=None)

    def give_up(self, job_id: str, task: str, payload: dict[str, Any], error: str) -> None:
        self._forget_failures(task, payload)
        self._update([job_id], last_error=error, failed_at=func.now(), alive_at=None)

    def finish(self, job_id: str, task: str, payload: dict[str, Any]) -> None:
        self._forget_failures(task, payload)
        self._s.execute(delete(Job).where(Job.id == job_id))

    def _forget_failures(self, task: str, payload: dict[str, Any]) -> None:
        """Earlier failures of the same work say nothing any more. A Drive folder is synced again
        and again, for example."""
        self._s.execute(
            delete(Job).where(
                Job.failed_at.is_not(None),
                Job.task == task,
                cast(Job.payload, JSONB) == cast(payload, JSONB),
            )
        )

    def forget_failed_file(self, store_file_id: UUID) -> None:
        self._s.execute(
            delete(Job).where(
                Job.failed_at.is_not(None),
                Job.payload["store_file_id"].as_string() == str(store_file_id),
            )
        )

    def counts(self, *, lost_after: timedelta, ignore_failed: list[str]) -> JobCounts:
        """A job counts as running until its worker was silent for `lost_after`."""
        open_, runs = Job.failed_at.is_(None), Job.alive_at >= func.now() - lost_after
        waits = open_ & or_(Job.alive_at.is_(None), ~runs)
        since = func.min(Job.run_at).filter(waits, Job.run_at <= func.now())
        row = self._s.execute(
            select(
                func.count().filter(waits),
                func.count().filter(open_, runs),
                func.count().filter(~open_, Job.task.not_in(ignore_failed)),
                func.now() - since,
            )
        ).one()
        return JobCounts(*row)

    def open_payloads(self, task: str) -> list[dict[str, Any]]:
        """Of the jobs that wait or run, not of those that were given up."""
        return list(
            self._s.scalars(select(Job.payload).where(Job.task == task, Job.failed_at.is_(None)))
        )

    def list_failed(self, *, ignore: list[str], limit: int) -> list[Job]:
        return list(
            self._s.scalars(
                select(Job)
                .where(Job.failed_at.is_not(None), Job.task.not_in(ignore))
                .order_by(Job.failed_at.desc(), Job.id)
                .limit(limit)
            )
        )

    def lock_failed(
        self,
        tasks: list[str],
        *,
        failed_before: timedelta,
        created_within: timedelta | None = None,
    ) -> list[Job]:
        statement = select(Job).where(
            Job.task.in_(tasks), Job.failed_at < func.now() - failed_before
        )
        if created_within is not None:
            statement = statement.where(Job.created_at > func.now() - created_within)
        return list(self._s.scalars(statement.with_for_update(skip_locked=True)))

    def start_over(self, job: Job, *, tries: int) -> None:
        job.tries, job.failed_at, job.sent_at = tries, None, None
        job.run_at = func.now()

    def forget_failed(self, *, older_than: timedelta, except_tasks: list[str]) -> None:
        self._s.execute(
            delete(Job).where(
                Job.failed_at < func.now() - older_than, Job.task.not_in(except_tasks)
            )
        )

    def list_unsent(self, ids: Iterable[str]) -> list[Job]:
        return list(
            self._s.scalars(select(Job).where(Job.id.in_(list(ids)), Job.sent_at.is_(None)))
        )

    def list_forgotten(self, *, older_than: timedelta, limit: int) -> list[Job]:
        """Saved but never handed to Pub/Sub, because the process stopped in between."""
        return list(
            self._s.scalars(
                select(Job)
                .where(
                    Job.sent_at.is_(None),
                    Job.failed_at.is_(None),
                    Job.created_at < func.now() - older_than,
                )
                .order_by(Job.created_at)
                .limit(limit)
            )
        )

    def mark_sent(self, ids: Iterable[str]) -> None:
        self._update(ids, sent_at=func.now())

    def _update(self, ids: Iterable[str], **values) -> None:
        self._s.execute(update(Job).where(Job.id.in_(list(ids))).values(**values))
