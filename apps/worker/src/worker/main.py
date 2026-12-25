"""Local worker entrypoint.

In cloud mode the Pub/Sub push subscription invokes /_internal/jobs on the
worker Cloud Run service, so this module is unused there.
"""

import logging
import threading
import time

from engine.config import get_settings
from engine.logging import configure_logging
from engine.queues import get_queue
from engine.queues.redis_queue import RedisQueue
from engine.ingestion import handlers  # noqa: F401  -- registers task handlers
from engine.services import check_embedding_setup

configure_logging()
log = logging.getLogger(__name__)

# How often to look for connected folders that are due, as in cloud. Each folder has its own due
# time, so this must be much shorter than the sync interval. With the same length, a
# check always comes just before the folder is due and the sync waits a whole round.
_DUE_CHECK_SECONDS = 30 * 60


def _start_connected_source_scheduler(queue: RedisQueue) -> None:
    sync_seconds = get_settings().google_drive_sync_interval_minutes * 60
    check_seconds = max(60, min(_DUE_CHECK_SECONDS, sync_seconds))

    def _loop() -> None:
        while True:
            try:
                # Nothing else retries a failed sync here. In cloud, Pub/Sub does.
                queue.enqueue("connected_sources_due_job", {"include_failed": True})
            except Exception:  # noqa: BLE001 — keep checking after a Redis restart
                log.exception("could not queue the check for due connected sources")
            time.sleep(check_seconds)

    thread = threading.Thread(target=_loop, name="connected-source-scheduler", daemon=True)
    thread.start()


def main() -> None:
    get_settings().require_secrets(sessions=False)
    check_embedding_setup()
    queue = get_queue()
    if not isinstance(queue, RedisQueue):
        raise RuntimeError("local worker only supports the redis queue backend")
    _start_connected_source_scheduler(queue)
    queue.run_worker()


if __name__ == "__main__":
    main()
