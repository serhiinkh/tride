from collections.abc import Iterable
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.models import Job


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
            .values(id=job_id, task=task, payload=payload, tries=1, sent_at=func.now())
            .on_conflict_do_update(
                index_elements=[Job.id],
                set_={"tries": Job.tries + 1, "sent_at": func.now()},
                where=Job.failed_at.is_(None),
            )
        )
        return self._s.get_one(Job, job_id, populate_existing=True)

    def keep_alive(self, job_id: str) -> None:
        self._update([job_id], alive_at=func.now())

    def try_later(self, job_id: str, error: str, pause: timedelta) -> None:
        self._update([job_id], last_error=error, run_at=func.now() + pause, alive_at=None)

    def give_up(self, job_id: str, error: str) -> None:
        self._update([job_id], last_error=error, failed_at=func.now(), alive_at=None)

    def finish(self, job_id: str) -> None:
        self._s.execute(delete(Job).where(Job.id == job_id))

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
