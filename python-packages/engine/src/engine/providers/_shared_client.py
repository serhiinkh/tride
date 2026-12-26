"""One SDK client per provider, also when threads ask for it first at the same time."""

from __future__ import annotations

from functools import cached_property
from threading import Lock
from typing import Any


class shared_client(cached_property):  # noqa: N801 — used as a decorator, like its base
    """`cached_property` that builds its value only once across threads.

    Since Python 3.12 `cached_property` has no lock, so threads can each build a client. Only
    one is kept, and a discarded client closes its connection while a request still uses it.
    """

    def __init__(self, func: Any) -> None:
        super().__init__(func)
        self._lock = Lock()

    def __get__(self, instance: Any, owner: type | None = None) -> Any:
        if instance is None:
            return self
        # A built client is found in the instance first, so this runs only until then.
        with self._lock:
            return super().__get__(instance, owner)
