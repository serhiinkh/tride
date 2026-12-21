from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto.usage import ModelUsageDTO, UsageReportDTO, UsageMetricsDTO, UsageProjectDTO
from api.repositories.usage_repository import UsageRepository


class UsageService:
    def __init__(self, session: Session) -> None:
        self._usage = UsageRepository(session)

    def projects(self) -> list[UsageProjectDTO]:
        return [
            UsageProjectDTO(id=project.id, name=project.name) for project in self._usage.projects()
        ]

    def get(
        self, project_id: UUID | None, days: int, *, unattributed: bool = False
    ) -> UsageReportDTO:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days)
        rows = [
            dict(row)
            for row in self._usage.aggregate(project_id, start, end, unattributed=unattributed)
        ]
        count_fields = (
            "request_count",
            "successful_count",
            "failed_count",
            "cancelled_count",
            "usage_available_count",
            "cost_available_count",
            "duration_ms_sum",
        )
        totals: dict[str, Any] = {name: sum(row[name] for row in rows) for name in count_fields}
        for name in ("input_tokens", "output_tokens", "total_tokens", "estimated_cost_usd"):
            known = [row[name] for row in rows if row[name] is not None]
            totals[name] = sum(known) if known else None
        return UsageReportDTO(
            period_start=start,
            period_end=end,
            totals=UsageMetricsDTO(**_metrics(totals)),
            models=[ModelUsageDTO(**_metrics(row)) for row in rows],
        )


def _metrics(row: dict[str, Any]) -> dict[str, Any]:
    values = row.copy()
    duration = values.pop("duration_ms_sum")
    values["avg_latency_ms"] = duration / row["request_count"] if row["request_count"] else None
    return values
