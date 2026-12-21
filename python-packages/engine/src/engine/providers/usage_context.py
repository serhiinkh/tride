"""Provider-independent project/operation attribution shared with gateway adapters."""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator
from uuid import UUID

_context: ContextVar[tuple[UUID | None, str]] = ContextVar(
    "model_usage_context", default=(None, "")
)


@contextmanager
def usage_context(project_id: UUID | None, operation: str) -> Iterator[None]:
    token = _context.set((project_id, operation))
    try:
        yield
    finally:
        _context.reset(token)


def current_usage_context() -> tuple[UUID | None, str]:
    return _context.get()
