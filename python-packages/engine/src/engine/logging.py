from __future__ import annotations

import json
import logging
import secrets
import sys
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from engine.config import get_settings


_trace_id: ContextVar[str] = ContextVar("trace_id", default="")
_span_id: ContextVar[str] = ContextVar("span_id", default="")
_trace_sampled: ContextVar[bool | None] = ContextVar("trace_sampled", default=None)
_request_id: ContextVar[str] = ContextVar("request_id", default="")


@dataclass(frozen=True)
class TraceContext:
    trace_id: str
    span_id: str = ""
    sampled: bool | None = None
    request_id: str = ""


class CloudLoggingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
        }
        trace = _trace_id.get()
        if trace:
            payload["traceId"] = trace
        project_id = get_settings().gcp_project_id
        if trace and project_id:
            payload["logging.googleapis.com/trace"] = f"projects/{project_id}/traces/{trace}"
        span = _span_id.get()
        if span:
            payload["spanId"] = span
            payload["logging.googleapis.com/spanId"] = span
        sampled = _trace_sampled.get()
        if sampled is not None:
            payload["logging.googleapis.com/trace_sampled"] = sampled
        request_id = _request_id.get()
        if request_id:
            payload["request_id"] = request_id
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    if settings.log_format == "json":
        handler.setFormatter(CloudLoggingFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    # Let our root handler format uvicorn logs too. This avoids duplicate
    # timestamps/formatting when running on Cloud Run.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True


def bind_trace_context(context: TraceContext) -> None:
    _trace_id.set(context.trace_id)
    _span_id.set(context.span_id)
    _trace_sampled.set(context.sampled)
    _request_id.set(context.request_id)


def clear_trace_context() -> None:
    _trace_id.set("")
    _span_id.set("")
    _trace_sampled.set(None)
    _request_id.set("")


def current_trace_context() -> TraceContext:
    return TraceContext(
        trace_id=_trace_id.get(),
        span_id=_span_id.get(),
        sampled=_trace_sampled.get(),
        request_id=_request_id.get(),
    )


def trace_context_to_dict() -> dict[str, Any]:
    context = current_trace_context()
    return {
        "trace_id": context.trace_id,
        "span_id": context.span_id,
        "sampled": context.sampled,
        "request_id": context.request_id,
    }


def trace_context_header() -> str | None:
    context = current_trace_context()
    if not context.trace_id:
        return None
    header = context.trace_id
    if context.span_id:
        header = f"{header}/{context.span_id}"
    if context.sampled is not None:
        header = f"{header};o={1 if context.sampled else 0}"
    return header


def trace_context_from_dict(data: dict[str, Any] | None) -> TraceContext:
    if not isinstance(data, dict):
        return TraceContext(trace_id=_new_trace_id(), request_id=str(uuid.uuid4()))
    sampled = data.get("sampled")
    return TraceContext(
        trace_id=str(data.get("trace_id") or _new_trace_id()),
        span_id=str(data.get("span_id") or ""),
        sampled=sampled if isinstance(sampled, bool) else None,
        request_id=str(data.get("request_id") or uuid.uuid4()),
    )


def parse_cloud_trace_context(header: str | None) -> TraceContext:
    request_id = str(uuid.uuid4())
    if not header:
        return TraceContext(trace_id=_new_trace_id(), request_id=request_id)

    trace_part, _, options_part = header.partition(";")
    trace_id, _, span_id = trace_part.partition("/")
    sampled: bool | None = None
    if options_part == "o=1":
        sampled = True
    elif options_part == "o=0":
        sampled = False
    return TraceContext(
        trace_id=trace_id.strip() or _new_trace_id(),
        span_id=span_id.strip(),
        sampled=sampled,
        request_id=request_id,
    )


def _new_trace_id() -> str:
    return secrets.token_hex(16)
