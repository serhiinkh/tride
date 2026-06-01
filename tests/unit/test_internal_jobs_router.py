from __future__ import annotations

from api.routers.internal import _trace_context_from_attributes


def test_trace_context_from_pubsub_attributes() -> None:
    context = _trace_context_from_attributes(
        {
            "trace_id": "105445aa7843bc8bf206b12000100000",
            "span_id": "42",
            "trace_sampled": "true",
            "request_id": "request-1",
        }
    )

    assert context == {
        "trace_id": "105445aa7843bc8bf206b12000100000",
        "span_id": "42",
        "sampled": True,
        "request_id": "request-1",
    }
