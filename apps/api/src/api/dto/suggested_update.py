from datetime import datetime
from typing import Any, Literal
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
    patch: str | None = None
    reason: str | None = None
    citations: list[dict[str, Any]]
    source_client_id: str | None = None
    source_user_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    status_changed_at: datetime | None = None
    # Why it was dismissed, if a reason was given. Set only when listing.
    dismissal_reason: str | None = None
    # Set only by applying: the file cannot be edited, so it got a note instead.
    added_as_note: bool = False


class SuggestedUpdatePreviewDTO(BaseModel):
    """`conflict` means the same lines changed since. `invalid` means the patch is broken."""

    state: Literal["ready", "conflict", "invalid", "read_only"]
    # Set when ready, and in a conflict unless the version it was suggested for is not
    # saved. In a conflict, `after` has the suggested version of the lines in question.
    before: str | None = None
    after: str | None = None
    # Hash of `before`.
    sha256: str | None = None
