from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ApiKeyDTO(BaseModel):
    """Internal representation of an API key. Never includes `hashed_key`."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    prefix: str
    label: str | None
    created_at: datetime


class ApiKeyMintedDTO(BaseModel):
    """Returned from cli.create_api_key — includes the full secret exactly once."""

    api_key: ApiKeyDTO
    secret: str
