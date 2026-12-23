from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SuggestedUpdateDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    target_file_id: UUID
    target_file_sha256: str
    status: str
    title: str
    problem: str
    patch: str | None = None
    rationale: str | None = None
    citations: list[dict[str, Any]]
    source_client_id: str | None = None
    source_user_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    status_changed_at: datetime | None = None
    # Why it was dismissed, if a reason was given. Set only when listing.
    dismissal_reason: str | None = None
