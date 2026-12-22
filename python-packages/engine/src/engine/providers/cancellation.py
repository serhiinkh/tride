"""Request-scoped cooperative cancellation, independent of HTTP connections."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TypeVar

T = TypeVar("T")
_probe: ContextVar[Callable[[], bool] | None] = ContextVar("generation_stop", default=None)


class GenerationCancelled(BaseException):
    """Control flow, not a provider failure. Must bypass retries and fallbacks."""


@contextmanager
def cancellation_scope(probe: Callable[[], bool]):
    token = _probe.set(probe)
    try:
        yield
    finally:
        _probe.reset(token)


def check_cancelled() -> None:
    probe = _probe.get()
    if probe is not None and probe():
        raise GenerationCancelled()


def cancellable_stream(stream: Iterator[T]) -> Iterator[T]:
    """Close this invocation's stream on stop, exhaustion, or consumer exit."""
    iterator = iter(stream)
    try:
        while True:
            check_cancelled()
            try:
                item = next(iterator)
            except StopIteration:
                return
            check_cancelled()
            yield item
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            close()
