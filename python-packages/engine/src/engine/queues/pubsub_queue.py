import json
import logging
from datetime import timedelta
from functools import cached_property
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from engine.db import get_sessionmaker
from engine.logging import trace_context_to_dict
from engine.models import Job
from engine.queues.base import new_job
from engine.repositories import JobRepository

log = logging.getLogger(__name__)

_WAITING = "jobs_to_send"
# Long enough that a job is not just being sent.
_FORGOTTEN_AFTER = timedelta(minutes=5)


class PubSubQueue:
    # Nothing reports a running job here, but no request may take longer.
    lost_after = timedelta(minutes=10)

    def __init__(self, project: str, topic: str) -> None:
        self.project = project
        self.topic = topic

    @cached_property
    def _publisher(self):
        from google.cloud import pubsub_v1

        return pubsub_v1.PublisherClient()

    @cached_property
    def _topic_path(self) -> str:
        return self._publisher.topic_path(self.project, self.topic)

    def enqueue(self, task_name: str, payload: dict[str, Any]) -> None:
        self._publish(
            {"task": task_name, "payload": payload, "trace_context": trace_context_to_dict()}
        )

    def enqueue_with(self, session: Session, task_name: str, payload: dict[str, Any]) -> None:
        """The row is saved with the other changes, and the message goes out after the commit. If
        that fails, `send_forgotten` finds the row."""
        job = new_job(task_name, payload)
        JobRepository(session).add(job)
        self._send_after_commit(session, job)

    def try_again(self, session: Session, job: Job, *, tries: int) -> None:
        JobRepository(session).start_over(job, tries=tries)
        self._send_after_commit(session, job)

    def _send_after_commit(self, session: Session, job: Job) -> None:
        if _WAITING not in session.info:
            session.info[_WAITING] = []
            event.listen(session, "after_commit", self._after_commit)
            event.listen(session, "after_rollback", _after_rollback)
        session.info[_WAITING].append(job.id)

    def send_forgotten(self) -> None:
        with get_sessionmaker()() as session:
            jobs = JobRepository(session)
            self._send(session, jobs.list_forgotten(older_than=_FORGOTTEN_AFTER, limit=500))

    def _after_commit(self, session: Session) -> None:
        # Only a savepoint, so other connections do not see the rows yet.
        if session.in_nested_transaction():
            return
        ids, session.info[_WAITING] = session.info[_WAITING], []
        if not ids:
            return
        try:
            with get_sessionmaker()() as own:
                # Read again, because a savepoint may have been undone.
                self._send(own, JobRepository(own).list_unsent(ids))
        except Exception:  # noqa: BLE001 — the change is saved, so it must not look failed
            log.exception("jobs could not be sent now, the regular check sends them")

    def _send(self, session: Session, jobs: list[Job]) -> None:
        sent = []
        try:
            for job in jobs:
                self._publish(
                    {
                        "id": job.id,
                        "task": job.task,
                        "payload": job.payload,
                        "trace_context": job.trace_context or {},
                    }
                )
                sent.append(job.id)
        finally:
            if sent:
                JobRepository(session).mark_sent(sent)
                session.commit()

    def _publish(self, message: dict[str, Any]) -> None:
        future = self._publisher.publish(
            self._topic_path,
            json.dumps(message).encode("utf-8"),
            **_trace_context_attributes(message["trace_context"]),
        )
        future.result(timeout=30)


def _after_rollback(session: Session) -> None:
    if not session.in_nested_transaction():
        session.info[_WAITING] = []


def _trace_context_attributes(trace_context: dict[str, Any]) -> dict[str, str]:
    attrs: dict[str, str] = {}
    if trace_context.get("trace_id"):
        attrs["trace_id"] = str(trace_context["trace_id"])
    if trace_context.get("span_id"):
        attrs["span_id"] = str(trace_context["span_id"])
    if trace_context.get("sampled") is not None:
        attrs["trace_sampled"] = "true" if trace_context["sampled"] else "false"
    return attrs
