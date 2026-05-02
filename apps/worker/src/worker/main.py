"""Local worker entrypoint.

In cloud mode the Pub/Sub push subscription invokes /_internal/jobs on the
worker Cloud Run service, so this module is unused there.
"""

import logging

from engine.queues import get_queue
from engine.queues.redis_queue import RedisQueue
from engine import ingestion  # noqa: F401  -- registers task handlers

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def main() -> None:
    queue = get_queue()
    if not isinstance(queue, RedisQueue):
        raise RuntimeError("local worker only supports the redis queue backend")
    queue.run_worker()


if __name__ == "__main__":
    main()
