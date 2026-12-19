import json
import logging
from functools import cached_property
from typing import Any

import redis

from engine.logging import (
    bind_trace_context,
    clear_trace_context,
    trace_context_from_dict,
    trace_context_to_dict,
)
from engine.queues.base import dispatch

log = logging.getLogger(__name__)

_QUEUE_KEY = "tride:jobs"


class RedisQueue:
    def __init__(self, url: str) -> None:
        self.url = url

    @cached_property
    def _redis(self):
        # BLPOP(timeout=0) waits indefinitely; Redis 8 defaults to a 5s socket timeout.
        return redis.Redis.from_url(self.url, socket_timeout=None)

    def enqueue(self, task_name: str, payload: dict[str, Any]) -> None:
        msg = json.dumps(
            {
                "task": task_name,
                "payload": payload,
                "trace_context": trace_context_to_dict(),
            }
        )
        self._redis.rpush(_QUEUE_KEY, msg)

    def run_worker(self) -> None:
        log.info("redis worker started, blocking on %s", _QUEUE_KEY)
        while True:
            item = self._redis.blpop(_QUEUE_KEY, timeout=0)
            if item is None:
                continue
            _, raw = item
            try:
                msg = json.loads(raw)
                bind_trace_context(trace_context_from_dict(msg.get("trace_context")))
                dispatch(msg["task"], msg.get("payload", {}))
            except Exception:  # noqa: BLE001 — worker must not die on a bad message
                log.exception("task failed")
            finally:
                clear_trace_context()
