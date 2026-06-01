"""Local worker entrypoint.

In cloud mode the Pub/Sub push subscription invokes /_internal/jobs on the
worker Cloud Run service, so this module is unused there.
"""

import threading
import time

from engine.config import get_settings
from engine.logging import configure_logging
from engine.queues import get_queue
from engine.queues.redis_queue import RedisQueue
from engine.ingestion import handlers  # noqa: F401  -- registers task handlers

configure_logging()


def _start_connected_source_scheduler(queue: RedisQueue) -> None:
    interval_seconds = max(60, get_settings().google_drive_sync_interval_minutes * 60)

    def _loop() -> None:
        queue.enqueue("connected_sources_due_job", {})
        while True:
            time.sleep(interval_seconds)
            queue.enqueue("connected_sources_due_job", {})

    thread = threading.Thread(target=_loop, name="connected-source-scheduler", daemon=True)
    thread.start()


def main() -> None:
    queue = get_queue()
    if not isinstance(queue, RedisQueue):
        raise RuntimeError("local worker only supports the redis queue backend")
    _start_connected_source_scheduler(queue)
    queue.run_worker()


if __name__ == "__main__":
    main()
