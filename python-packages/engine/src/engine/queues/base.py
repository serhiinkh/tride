from collections.abc import Callable
from datetime import timedelta
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy.orm import Session

from engine.logging import trace_context_to_dict
from engine.models import Job


TASKS: dict[str, Callable[[dict[str, Any]], None]] = {}


def register(
    name: str,
) -> Callable[[Callable[[dict[str, Any]], None]], Callable[[dict[str, Any]], None]]:
    """Decorator that registers a task handler under `name`.

    Both the local worker loop and the Pub/Sub push handler dispatch through
    this registry, so task functions stay pure Python.
    """

    def decorator(fn):
        TASKS[name] = fn
        return fn

    return decorator


def dispatch(name: str, payload: dict[str, Any]) -> None:
    handler = TASKS.get(name)
    if handler is None:
        from engine.ingestion import handlers  # noqa: F401  -- loads built-in task handlers

        handler = TASKS.get(name)
    if handler is None:
        raise KeyError(f"no handler registered for task {name!r}")
    handler(payload)


def new_job(task_name: str, payload: dict[str, Any]) -> Job:
    return Job(
        id=uuid4().hex, task=task_name, payload=payload, trace_context=trace_context_to_dict()
    )


class TaskQueue(Protocol):
    def enqueue(self, task_name: str, payload: dict[str, Any]) -> None:
        """Right away, whatever happens to the caller's own changes."""

    def enqueue_with(self, session: Session, task_name: str, payload: dict[str, Any]) -> None:
        """Together with the changes of this session. Call it before the commit, so there is
        never a saved change without its job."""

    def try_again(self, session: Session, job: Job, *, tries: int) -> None:
        """Start a job that was given up, with the next commit. `tries` count as used."""

    # How long a running job can be silent before its worker counts as stopped.
    lost_after: timedelta

    def send_forgotten(self) -> None:
        """Hand over jobs that were saved but never sent."""
