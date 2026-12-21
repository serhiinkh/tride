from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from engine.models.model_usage import ModelUsage


class ModelUsageRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def record(self, values: dict[str, Any]) -> None:
        self._session.add(ModelUsage(**values))
