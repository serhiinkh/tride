from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class FileDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    filename: str
    mime_type: str
    byte_size: int
    sha256: str
    storage_key: str
    created_at: datetime
