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
from engine import ingestion  # noqa: F401  -- registers task handlers

configure_logging()
log = logging.getLogger(__name__)


def _prewarm_docling() -> None:
    """Force model load + accelerator init before we accept any jobs.

    Without this, the very first ingest job pays a ~2 minute cold-start tax
    (HF metadata round-trip + layout/TableFormer model load + mps kernel
    compile + tokenizer load). Doing it at boot moves that cost off the
    user's perceived upload latency.
    """
    from engine.ingestion.docling_pipeline import _converter, _chunker

    log.info("prewarm: loading Docling pipeline…")
    started = time.monotonic()
    _converter()
    _chunker(max_tokens=None, merge_peers=True)
    log.info("prewarm: ready in %.1fs", time.monotonic() - started)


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
    if not get_settings().parse_service_url:
        _prewarm_docling()
    _start_connected_source_scheduler(queue)
    queue.run_worker()


if __name__ == "__main__":
    main()
