from __future__ import annotations

import json
import logging

from engine.config import get_settings
from engine.logging import (
    CloudLoggingFormatter,
    TraceContext,
    bind_trace_context,
    clear_trace_context,
    parse_cloud_trace_context,
    trace_context_header,
)


def test_cloud_trace_context_parser() -> None:
    context = parse_cloud_trace_context("105445aa7843bc8bf206b12000100000/42;o=1")

    assert context.trace_id == "105445aa7843bc8bf206b12000100000"
    assert context.span_id == "42"
    assert context.sampled is True
    assert context.request_id


def test_cloud_trace_context_parser_generates_trace_without_header() -> None:
    context = parse_cloud_trace_context(None)

    assert len(context.trace_id) == 32
    assert context.span_id == ""
    assert context.request_id


def test_trace_context_header_round_trips_bound_context() -> None:
    bind_trace_context(
        TraceContext(
            trace_id="105445aa7843bc8bf206b12000100000",
            span_id="42",
            sampled=True,
            request_id="request-1",
        )
    )
    try:
        assert trace_context_header() == "105445aa7843bc8bf206b12000100000/42;o=1"
    finally:
        clear_trace_context()


def test_cloud_logging_formatter_emits_gcp_trace_fields(monkeypatch) -> None:
    monkeypatch.setenv("GCP_PROJECT_ID", "tride-test")
    get_settings.cache_clear()
    bind_trace_context(
        TraceContext(
            trace_id="105445aa7843bc8bf206b12000100000",
            span_id="42",
            sampled=True,
            request_id="request-1",
        )
    )
    try:
        record = logging.LogRecord(
            name="test.logger",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello %s",
            args=("world",),
            exc_info=None,
        )

        payload = json.loads(CloudLoggingFormatter().format(record))
    finally:
        clear_trace_context()
        get_settings.cache_clear()

    assert payload == {
        "severity": "INFO",
        "message": "hello world",
        "logger": "test.logger",
        "traceId": "105445aa7843bc8bf206b12000100000",
        "logging.googleapis.com/trace": (
            "projects/tride-test/traces/105445aa7843bc8bf206b12000100000"
        ),
        "spanId": "42",
        "logging.googleapis.com/spanId": "42",
        "logging.googleapis.com/trace_sampled": True,
        "request_id": "request-1",
    }
