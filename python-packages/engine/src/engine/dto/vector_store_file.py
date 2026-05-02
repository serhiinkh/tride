from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class VectorStoreFileDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    vector_store_id: UUID
    file_id: UUID
    status: str
    attributes: dict[str, Any]
    chunking_strategy: dict[str, Any]
    pending_chunk_count: int | None
    error: str | None
    created_at: datetime
    completed_at: datetime | None
