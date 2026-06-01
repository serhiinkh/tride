from collections.abc import Callable
from typing import Any, Protocol


TASKS: dict[str, Callable[[dict[str, Any]], None]] = {}


def register(
    name: str,
) -> Callable[[Callable[[dict[str, Any]], None]], Callable[[dict[str, Any]], None]]:
    """Decorator that registers a task handler under `name`.

    Both the Redis worker loop and the Pub/Sub push handler dispatch through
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


class TaskQueue(Protocol):
    def enqueue(self, task_name: str, payload: dict[str, Any]) -> None: ...
