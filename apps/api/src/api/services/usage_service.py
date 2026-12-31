from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto.usage import (
    ActivityUsageDTO,
    ModelUsageDTO,
    UsageReportDTO,
    UsageMetricsDTO,
    UsageProjectDTO,
)
from api.repositories.usage_repository import UsageRepository
from engine.providers.decisions import get_decision_provider


# A single failed request is normal, and Tride repeats it.
_FAILURES_THAT_COUNT = 3
_MODEL_KINDS = ("generation", "embedding", "decision")

ModelReason = Literal["access", "limit", "not_found", "other"]


@dataclass(frozen=True)
class ModelState:
    kind: str
    model: str
    last_request_at: datetime
    failing: bool
    failures: int
    failing_since: datetime | None
    reason: ModelReason | None
    # A preview without a promise about where Google processes the text.
    no_residency: bool


class UsageService:
    def __init__(self, session: Session) -> None:
        self._usage = UsageRepository(session)

    def projects(self) -> list[UsageProjectDTO]:
        return [
            UsageProjectDTO(id=project.id, name=project.name) for project in self._usage.projects()
        ]

    def model_states(self) -> list[ModelState]:
        """Whether the models answer, for each kind that was used."""
        return [state for kind in _MODEL_KINDS if (state := self._model_state(kind))]

    def _model_state(self, kind: str) -> ModelState | None:
        """From the requests that Tride made anyway, so looking at the page costs nothing."""
        latest = self._usage.latest(kind)
        if latest is None or (kind == "decision" and get_decision_provider() is None):
            return None
        failures, since = self._usage.failures_since_success(kind)
        return ModelState(
            kind=kind,
            model=latest.model,
            last_request_at=latest.started_at,
            failing=failures >= _FAILURES_THAT_COUNT,
            failures=failures,
            failing_since=since,
            reason=_model_reason(latest.error_status) if failures else None,
            no_residency=kind == "decision" and latest.provider == "vertex_ai",
        )

    def get(
        self, project_id: UUID | None, days: int, *, unattributed: bool = False
    ) -> UsageReportDTO:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days)
        rows = [
            dict(row)
            for row in self._usage.aggregate(project_id, start, end, unattributed=unattributed)
        ]
        by_model: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
        by_activity: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_model[tuple(row[name] for name in ("provider", "model", "route", "kind"))].append(
                row
            )
            by_activity[_activity(row["operation"])].append(row)
        models = [
            ModelUsageDTO(
                provider=key[0],
                model=key[1],
                route=key[2],
                kind=key[3],
                **_metrics(_sum(group)),
            )
            for key, group in by_model.items()
        ]
        models.sort(
            key=lambda model: (
                -model.request_count,
                model.provider,
                model.model,
                model.route,
                model.kind,
            )
        )
        return UsageReportDTO(
            period_start=start,
            period_end=end,
            totals=UsageMetricsDTO(**_metrics(_sum(rows))),
            models=models,
            activities=[
                ActivityUsageDTO(activity=activity, **_metrics(_sum(by_activity[activity])))
                for activity in dict.fromkeys([*_ACTIVITIES.values(), "other"])
                if by_activity[activity]
            ],
        )


_ACTIVITIES = {
    "chat.synthesize": "answer_generation",
    "search.answer": "answer_generation",
    # Recorded by the removed fixed-route planner. Kept so earlier usage still groups.
    "chat.plan": "answer_planning",
    "chat.orchestrate": "answer_planning",
    "chat.decide": "answer_planning",
    "chat.check_citations": "citation_checks",
    "search.embed": "search_embeddings",
    "search.rewrite": "search_rewrite",
    "document.embed": "document_embeddings",
    "document.summarize": "document_summaries",
    "document.connect": "document_connections",
    "project.brief": "project_introductions",
}


def _activity(operation: str) -> str:
    return _ACTIVITIES.get(operation, "other")


def _sum(rows: list[dict[str, Any]]) -> dict[str, Any]:
    count_fields = (
        "request_count",
        "successful_count",
        "failed_count",
        "cancelled_count",
        "usage_available_count",
        "cost_available_count",
        "cost_missing_usage_count",
        "cost_missing_pricing_count",
        "cost_failed_request_count",
        "duration_ms_sum",
    )
    totals: dict[str, Any] = {name: sum(row[name] for row in rows) for name in count_fields}
    for name in ("input_tokens", "output_tokens", "total_tokens", "estimated_cost_usd"):
        known = [row[name] for row in rows if row[name] is not None]
        totals[name] = sum(known) if known else None
    return totals


def _metrics(row: dict[str, Any]) -> dict[str, Any]:
    values = row.copy()
    duration = values.pop("duration_ms_sum")
    values["avg_latency_ms"] = duration / row["request_count"] if row["request_count"] else None
    return values


def _model_reason(status: int | None) -> ModelReason:
    if status in (401, 403):
        return "access"
    if status in (402, 429):
        return "limit"
    return "not_found" if status == 404 else "other"
