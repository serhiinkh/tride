from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import RowMapping, case, func, select
from sqlalchemy.orm import Session

from engine.models import ModelUsage, Project


class UsageRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def projects(self) -> list[Project]:
        return list(self._session.scalars(select(Project).order_by(Project.name, Project.id)))

    def aggregate(
        self,
        project_id: UUID | None,
        start: datetime,
        end: datetime,
        *,
        unattributed: bool = False,
    ) -> list[RowMapping]:
        usage = ModelUsage
        dimensions = [usage.provider, usage.model, usage.route, usage.kind]
        statement = (
            select(
                *dimensions,
                func.count().label("request_count"),
                *[
                    func.sum(case((usage.status == status, 1), else_=0)).label(label)
                    for status, label in (
                        ("success", "successful_count"),
                        ("error", "failed_count"),
                        ("cancelled", "cancelled_count"),
                    )
                ],
                func.count(usage.total_tokens).label("usage_available_count"),
                func.count(usage.estimated_cost_usd).label("cost_available_count"),
                func.sum(usage.total_tokens).label("total_tokens"),
                func.sum(usage.input_tokens).label("input_tokens"),
                func.sum(usage.output_tokens).label("output_tokens"),
                func.sum(usage.estimated_cost_usd).label("estimated_cost_usd"),
                func.sum(usage.duration_ms).label("duration_ms_sum"),
            )
            .where(
                usage.started_at >= start,
                usage.started_at < end,
            )
            .group_by(*dimensions)
            .order_by(func.count().desc(), *dimensions)
        )
        if project_id is not None:
            statement = statement.where(usage.project_id == project_id)
        elif unattributed:
            statement = statement.where(usage.project_id.is_(None))
        return list(self._session.execute(statement).mappings())
