from functools import lru_cache

from engine.config import get_settings
from engine.queues.base import TASKS, TaskQueue, register
from engine.queues.postgres_queue import PostgresQueue
from engine.queues.pubsub_queue import PubSubQueue


@lru_cache
def get_queue() -> TaskQueue:
    s = get_settings()
    if s.queue_backend == "postgres":
        return PostgresQueue()
    if s.queue_backend == "pubsub":
        if not s.pubsub_project or not s.pubsub_topic:
            raise RuntimeError(
                "PUBSUB_PROJECT and PUBSUB_TOPIC must be set for queue_backend=pubsub"
            )
        return PubSubQueue(s.pubsub_project, s.pubsub_topic)
    raise RuntimeError(f"unknown queue backend: {s.queue_backend}")


__all__ = ["TASKS", "TaskQueue", "register", "get_queue"]
