from __future__ import annotations

import json
import logging
import secrets
import sys
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from engine.config import get_settings


_trace_id: ContextVar[str] = ContextVar("trace_id", default="")
_span_id: ContextVar[str] = ContextVar("span_id", default="")
_trace_sampled: ContextVar[bool | None] = ContextVar("trace_sampled", default=None)


@dataclass(frozen=True)
class TraceContext:
    trace_id: str
    span_id: str = ""
    sampled: bool | None = None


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
            payload["logging.googleapis.com/spanId"] = span
        sampled = _trace_sampled.get()
        if sampled is not None:
            payload["logging.googleapis.com/trace_sampled"] = sampled
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if hasattr(record, "model_usage"):
            payload["model_usage"] = record.model_usage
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


def clear_trace_context() -> None:
    _trace_id.set("")
    _span_id.set("")
    _trace_sampled.set(None)


def current_trace_context() -> TraceContext:
    return TraceContext(
        trace_id=_trace_id.get(),
        span_id=_span_id.get(),
        sampled=_trace_sampled.get(),
    )


def trace_context_to_dict() -> dict[str, Any]:
    context = current_trace_context()
    return {
        "trace_id": context.trace_id,
        "span_id": context.span_id,
        "sampled": context.sampled,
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
        return TraceContext(trace_id=_new_trace_id())
    sampled = data.get("sampled")
    return TraceContext(
        trace_id=str(data.get("trace_id") or _new_trace_id()),
        span_id=str(data.get("span_id") or ""),
        sampled=sampled if isinstance(sampled, bool) else None,
    )


def parse_cloud_trace_context(header: str | None) -> TraceContext:
    if not header:
        return TraceContext(trace_id=_new_trace_id())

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
    )


def _new_trace_id() -> str:
    return secrets.token_hex(16)
