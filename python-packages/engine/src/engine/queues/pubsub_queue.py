import json
from functools import cached_property
from typing import Any

from engine.logging import trace_context_to_dict


class PubSubQueue:
    def __init__(self, project: str, topic: str) -> None:
        self.project = project
        self.topic = topic

    @cached_property
    def _publisher(self):
        from google.cloud import pubsub_v1

        return pubsub_v1.PublisherClient()

    @cached_property
    def _topic_path(self) -> str:
        return self._publisher.topic_path(self.project, self.topic)

    def enqueue(self, task_name: str, payload: dict[str, Any]) -> None:
        msg = json.dumps(
            {
                "task": task_name,
                "payload": payload,
                "trace_context": trace_context_to_dict(),
            }
        ).encode("utf-8")
        future = self._publisher.publish(self._topic_path, msg)
        future.result(timeout=30)
