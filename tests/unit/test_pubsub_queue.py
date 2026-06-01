from __future__ import annotations

import json

from engine.logging import TraceContext, bind_trace_context, clear_trace_context
from engine.queues.pubsub_queue import PubSubQueue


class _Future:
    def result(self, timeout: int) -> None:
        assert timeout == 30


class _Publisher:
    def __init__(self) -> None:
        self.published: list[tuple[str, bytes, dict[str, str]]] = []

    def topic_path(self, project: str, topic: str) -> str:
        return f"projects/{project}/topics/{topic}"

    def publish(self, topic_path: str, data: bytes, **attrs: str) -> _Future:
        self.published.append((topic_path, data, attrs))
        return _Future()


def test_pubsub_enqueue_publishes_trace_context_as_attributes() -> None:
    publisher = _Publisher()
    queue = PubSubQueue("tride-test", "jobs")
    queue.__dict__["_publisher"] = publisher

    bind_trace_context(
        TraceContext(
            trace_id="105445aa7843bc8bf206b12000100000",
            span_id="42",
            sampled=True,
            request_id="request-1",
        )
    )
    try:
        queue.enqueue("ingest_job", {"store_file_id": "sf_1"})
    finally:
        clear_trace_context()

    assert len(publisher.published) == 1
    topic_path, data, attrs = publisher.published[0]
    assert topic_path == "projects/tride-test/topics/jobs"
    assert attrs == {
        "trace_id": "105445aa7843bc8bf206b12000100000",
        "span_id": "42",
        "trace_sampled": "true",
        "request_id": "request-1",
    }

    body = json.loads(data)
    assert body["trace_context"] == {
        "trace_id": "105445aa7843bc8bf206b12000100000",
        "span_id": "42",
        "sampled": True,
        "request_id": "request-1",
    }
