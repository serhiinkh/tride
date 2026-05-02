from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ProjectDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    created_by_user_id: UUID
    created_at: datetime


class ProjectMemberDTO(BaseModel):
    """A project member, joined with their user info for API responses."""

    model_config = ConfigDict(from_attributes=True)

    project_id: UUID
    user_id: UUID
    email: str
    name: str | None
    role: str
    added_at: datetime
