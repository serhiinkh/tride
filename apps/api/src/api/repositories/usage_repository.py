from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import RowMapping, and_, case, func, or_, select
from sqlalchemy.orm import Session

from engine.models import ModelUsage, Project


# The test request before an admin changes a model.
MODEL_CHECK = "model.check"
# A model that failed the test is not used, so it says nothing about the models in use.
_IN_USE = or_(ModelUsage.operation != MODEL_CHECK, ModelUsage.status == "success")


class UsageRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def projects(self) -> list[Project]:
        return list(self._session.scalars(select(Project).order_by(Project.name, Project.id)))

    def latest(self, kind: str) -> ModelUsage | None:
        """The newest request that ended by itself."""
        return self._session.scalar(
            select(ModelUsage)
            .where(ModelUsage.kind == kind, ModelUsage.status != "cancelled", _IN_USE)
            .order_by(ModelUsage.started_at.desc())
            .limit(1)
        )

    def failures_since_success(self, kind: str) -> tuple[int, datetime | None]:
        """How many requests failed since one worked, and when the first of them started."""
        last_success = (
            select(func.max(ModelUsage.started_at))
            .where(ModelUsage.kind == kind, ModelUsage.status == "success")
            .scalar_subquery()
        )
        count, first = self._session.execute(
            select(func.count(), func.min(ModelUsage.started_at)).where(
                ModelUsage.kind == kind,
                ModelUsage.status == "error",
                _IN_USE,
                or_(last_success.is_(None), ModelUsage.started_at > last_success),
            )
        ).one()
        return count, first

    def aggregate(
        self,
        project_id: UUID | None,
        start: datetime,
        end: datetime,
        *,
        unattributed: bool = False,
    ) -> list[RowMapping]:
        usage = ModelUsage
        dimensions = [usage.provider, usage.model, usage.route, usage.kind, usage.operation]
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
                func.sum(
                    case(
                        (
                            and_(
                                usage.estimated_cost_usd.is_(None),
                                usage.status == "success",
                                or_(usage.input_tokens.is_(None), usage.output_tokens.is_(None)),
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ).label("cost_missing_usage_count"),
                func.sum(
                    case(
                        (
                            and_(
                                usage.estimated_cost_usd.is_(None),
                                usage.status == "success",
                                usage.input_tokens.is_not(None),
                                usage.output_tokens.is_not(None),
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ).label("cost_missing_pricing_count"),
                func.sum(
                    case(
                        (
                            and_(
                                usage.estimated_cost_usd.is_(None),
                                usage.status != "success",
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ).label("cost_failed_request_count"),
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
