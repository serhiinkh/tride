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
        trace_context = trace_context_to_dict()
        msg = json.dumps(
            {
                "task": task_name,
                "payload": payload,
                "trace_context": trace_context,
            }
        ).encode("utf-8")
        future = self._publisher.publish(
            self._topic_path,
            msg,
            **_trace_context_attributes(trace_context),
        )
        future.result(timeout=30)


def _trace_context_attributes(trace_context: dict[str, Any]) -> dict[str, str]:
    attrs: dict[str, str] = {}
    if trace_context.get("trace_id"):
        attrs["trace_id"] = str(trace_context["trace_id"])
    if trace_context.get("span_id"):
        attrs["span_id"] = str(trace_context["span_id"])
    if trace_context.get("sampled") is not None:
        attrs["trace_sampled"] = "true" if trace_context["sampled"] else "false"
    if trace_context.get("request_id"):
        attrs["request_id"] = str(trace_context["request_id"])
    return attrs
