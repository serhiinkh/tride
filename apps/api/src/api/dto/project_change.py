from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ProjectChangeDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int
    file_id: UUID
    filename: str
    action: str
    via: str
    actor_user_id: UUID | None = None
    actor_name: str | None = None
    client_name: str | None = None
    reason: str | None = None
    suggested_update_id: UUID | None = None
    proposal_title: str | None = None
    proposal_rationale: str | None = None
    proposed_by_name: str | None = None
    after_sha256: str | None = None
    version_key: str | None = None
    details: dict[str, Any]
    created_at: datetime


class ProjectChangePageDTO(BaseModel):
    changes: list[ProjectChangeDTO]
    next_before_number: int | None = None


class ProjectChangesSinceDTO(BaseModel):
    """Oldest first."""

    changes: list[ProjectChangeDTO]
    # Pass as `since_number` next time.
    next_since_number: int
    has_more: bool


class ProjectChangeContentDTO(BaseModel):
    before: str | None = None
    after: str
    # The change replaced content that history does not have.
    before_missing: bool = False
