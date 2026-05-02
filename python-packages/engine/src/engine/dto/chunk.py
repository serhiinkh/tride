from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ChunkDTO(BaseModel):
    """Full chunk metadata. `embedding` is intentionally omitted — it's heavy
    and only meaningful inside the vector store."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    vector_store_id: UUID
    vector_store_file_id: UUID
    ordinal: int
    content: str
    page_no: int | None
    token_count: int | None
    created_at: datetime


class ChunkPreviewDTO(BaseModel):
    """Lightweight projection used by `GET /v1/files/{id}/chunks`."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    vector_store_file_id: UUID
    vector_store_id: UUID
    ordinal: int
    page_no: int | None
    content: str
