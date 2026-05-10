from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class StoreFileDTO(BaseModel):
    """An attachment of a file to a store within a project."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    store_id: UUID
    file_id: UUID
    status: str
    attributes: dict[str, Any]
    chunking_strategy: dict[str, Any]
    pending_chunk_count: int | None
    error: str | None
    summary: str | None = None
    label: str | None = None
    summary_error: str | None = None
    created_at: datetime
    completed_at: datetime | None
