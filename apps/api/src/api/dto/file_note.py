from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class FileNoteDTO(BaseModel):
    id: UUID
    title: str
    old_text: str
    new_text: str
    reason: str | None = None
    # None when the person has no name or was deleted.
    created_by_name: str | None = None
    created_at: datetime
    # The file may already say what the note says.
    file_changed_since: bool
