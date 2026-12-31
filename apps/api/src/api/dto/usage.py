from datetime import datetime
from decimal import Decimal
from uuid import UUID
from typing import Literal

from pydantic import BaseModel


Activity = Literal[
    "answer_generation",
    "answer_planning",
    "citation_checks",
    "search_embeddings",
    "search_rewrite",
    "document_embeddings",
    "document_connections",
    "document_summaries",
    "project_introductions",
    "other",
]


class UsageMetricsDTO(BaseModel):
    request_count: int
    successful_count: int
    failed_count: int
    cancelled_count: int
    usage_available_count: int
    cost_available_count: int
    cost_missing_usage_count: int
    cost_missing_pricing_count: int
    cost_failed_request_count: int
    total_tokens: int | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: Decimal | None
    avg_latency_ms: float | None


class ModelUsageDTO(UsageMetricsDTO):
    provider: str
    model: str
    route: str
    kind: str


class ActivityUsageDTO(UsageMetricsDTO):
    activity: Activity


class UsageReportDTO(BaseModel):
    period_start: datetime
    period_end: datetime
    totals: UsageMetricsDTO
    models: list[ModelUsageDTO]
    activities: list[ActivityUsageDTO]


class UsageProjectDTO(BaseModel):
    id: UUID
    name: str
