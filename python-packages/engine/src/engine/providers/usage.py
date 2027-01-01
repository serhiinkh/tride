"""Best-effort, content-free usage recording for each provider invocation attempt."""

from __future__ import annotations

import json
import logging
from engine.providers.cancellation import GenerationCancelled, check_cancelled
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from time import perf_counter
from typing import Any, Iterator
from uuid import uuid4

from engine.config import get_settings
from engine.db import get_sessionmaker
from engine.logging import current_trace_context
from engine.providers.pricing import PRICING_VERSION, estimate_cost
from engine.providers.usage_context import current_usage_context
from engine.repositories.model_usage_repository import ModelUsageRepository

log = logging.getLogger(__name__)
_TOKEN_FIELDS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "cached_input_tokens",
    "reasoning_tokens",
)


def _get(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def _integer(value: Any, *, signed: bool = False) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and (signed or value >= 0):
        return value
    return None


def _money(value: Any) -> Decimal | None:
    try:
        result = Decimal(str(value))
        return result if result.is_finite() and result >= 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


@dataclass
class CallUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    reported_cost_usd: Decimal | None = None
    pricing_supported: bool = True

    def reported_usd(self, value: Any) -> None:
        cost = _money(value)
        if cost is not None:
            self.reported_cost_usd = cost

    def _snapshot(self, **values: int | None) -> None:
        for key, value in values.items():
            if value is not None:
                setattr(self, key, value)

    def gemini(self, usage: Any, *, embedding: bool = False) -> None:
        if usage is None:
            return
        for field in ("traffic_type", "service_tier"):
            tier = _get(usage, field)
            if tier is not None and str(getattr(tier, "value", tier)).upper() not in {
                "ON_DEMAND",
                "STANDARD",
                "TRAFFIC_TYPE_UNSPECIFIED",
                "SERVICE_TIER_UNSPECIFIED",
            }:
                self.pricing_supported = False
        prompt = _integer(_get(usage, "prompt_token_count"))
        tool = _integer(_get(usage, "tool_use_prompt_token_count")) or 0
        answer = _integer(_get(usage, "candidates_token_count"))
        if answer is None:
            answer = _integer(_get(usage, "response_token_count"))
        reasoning = _integer(_get(usage, "thoughts_token_count"))
        self._snapshot(
            input_tokens=prompt + tool if prompt is not None else None,
            output_tokens=0
            if embedding and prompt is not None
            else (answer + (reasoning or 0) if answer is not None else None),
            total_tokens=_integer(_get(usage, "total_token_count")),
            cached_input_tokens=_integer(_get(usage, "cached_content_token_count")),
            reasoning_tokens=reasoning,
        )

    def decision(self, usage: Any) -> None:
        """Gemini Decisions API usage: input tokens only, never output."""
        if usage is None:
            return
        tokens = _integer(_get(usage, "total_input_tokens"))
        self._snapshot(
            input_tokens=tokens,
            output_tokens=0 if tokens is not None else None,
            total_tokens=_integer(_get(usage, "total_tokens")),
            cached_input_tokens=_integer(_get(usage, "total_cached_tokens")),
        )

    def openai_decision(self, usage: Any) -> None:
        """OpenAI Decisions API usage: output is not charged."""
        if usage is None:
            return
        self._snapshot(
            input_tokens=_integer(_get(usage, "input_tokens")),
            output_tokens=_integer(_get(usage, "output_tokens")),
            total_tokens=_integer(_get(usage, "total_tokens")),
            cached_input_tokens=_integer(
                _get(_get(usage, "input_tokens_details"), "cached_tokens")
            ),
        )

    def openai_response(self, usage: Any) -> None:
        """OpenAI Responses API usage. Reasoning is part of the output tokens."""
        if usage is None:
            return
        self._snapshot(
            input_tokens=_integer(_get(usage, "input_tokens")),
            output_tokens=_integer(_get(usage, "output_tokens")),
            total_tokens=_integer(_get(usage, "total_tokens")),
            cached_input_tokens=_integer(
                _get(_get(usage, "input_tokens_details"), "cached_tokens")
            ),
            reasoning_tokens=_integer(
                _get(_get(usage, "output_tokens_details"), "reasoning_tokens")
            ),
        )

    def openai(self, usage: Any, *, embedding: bool = False, reported_usd: bool = False) -> None:
        if usage is None:
            return
        prompt = _integer(_get(usage, "prompt_tokens"))
        self._snapshot(
            input_tokens=prompt,
            output_tokens=0
            if embedding and prompt is not None
            else _integer(_get(usage, "completion_tokens")),
            total_tokens=_integer(_get(usage, "total_tokens")),
            cached_input_tokens=_integer(
                _get(_get(usage, "prompt_tokens_details"), "cached_tokens")
            ),
            reasoning_tokens=_integer(
                _get(_get(usage, "completion_tokens_details"), "reasoning_tokens")
            ),
        )
        if reported_usd:
            self.reported_usd(_get(usage, "cost"))

    def langchain(self, usage: Any) -> None:
        """LangChain stream chunks carry additive deltas, not native Gemini snapshots."""
        if usage is None:
            return
        values = {key: _get(usage, key) for key in _TOKEN_FIELDS[:3]}
        values["cached_input_tokens"] = _get(_get(usage, "input_token_details"), "cache_read")
        values["reasoning_tokens"] = _get(_get(usage, "output_token_details"), "reasoning")
        for key, raw in values.items():
            # LangChain may send a negative correction for a previous input count.
            value = _integer(raw, signed=True)
            if value is not None:
                setattr(self, key, (getattr(self, key) or 0) + value)


def persist_usage(values: dict[str, Any]) -> None:
    with get_sessionmaker()() as session:
        ModelUsageRepository(session).record(values)
        session.commit()


@contextmanager
def model_call(
    *,
    provider: str,
    model: str,
    kind: str = "generation",
    route: str = "direct",
    pricing_provider: str | None = None,
    location: str | None = None,
) -> Iterator[CallUsage]:
    check_cancelled()
    project_id, operation = current_usage_context()
    started_at = datetime.now(timezone.utc)
    started = perf_counter()
    usage = CallUsage()
    status, error_type, error_status = "success", None, None
    try:
        yield usage
        check_cancelled()
    except BaseException as error:
        status = (
            "cancelled"
            if isinstance(error, (GeneratorExit, KeyboardInterrupt, GenerationCancelled))
            or type(error).__name__ == "CancelledError"
            else "error"
        )
        error_type = type(error).__name__[:128]
        error_status = _integer(getattr(error, "status_code", getattr(error, "code", None)))
        raise
    finally:
        try:
            tokens = {key: _integer(getattr(usage, key)) for key in _TOKEN_FIELDS}
            if (
                tokens["total_tokens"] is None
                and tokens["input_tokens"] is not None
                and tokens["output_tokens"] is not None
            ):
                tokens["total_tokens"] = tokens["input_tokens"] + tokens["output_tokens"]
            estimate = (
                estimate_cost(
                    pricing_provider,
                    model,
                    started_at,
                    tokens["input_tokens"],
                    tokens["output_tokens"],
                    tokens["cached_input_tokens"],
                    location=location,
                )
                if status == "success" and usage.pricing_supported
                else None
            )
            values = dict(
                id=uuid4(),
                project_id=project_id,
                operation=(operation or kind)[:64],
                trace_id=current_trace_context().trace_id[:128] or None,
                provider=provider[:32],
                model=model[:255],
                route=route,
                kind=kind,
                started_at=started_at,
                duration_ms=max(0, round((perf_counter() - started) * 1000)),
                status=status,
                error_type=error_type,
                error_status=error_status,
                **tokens,
                estimated_cost_usd=estimate,
                reported_cost_usd=usage.reported_cost_usd,
                pricing_version=PRICING_VERSION if estimate is not None else None,
            )
            stored = True
            try:
                persist_usage(values)
            except Exception:
                stored = False
                # Do not log raw DB errors, which may contain secrets or SQL values.
            payload = {
                key: str(value)
                if isinstance(value, (Decimal, datetime))
                or key in {"id", "project_id"}
                and value is not None
                else value
                for key, value in values.items()
            }
            payload["stored"] = stored
            message = "model_usage" if get_settings().log_format == "json" else json.dumps(payload)
            log.info(message, extra={"model_usage": payload})
        except Exception:
            # Telemetry, pricing, or logging failures must never replace a model result/error.
            pass
