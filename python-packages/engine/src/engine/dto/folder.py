from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class FolderDTO(BaseModel):
    """A folder inside a project. `parent_folder_id IS NULL` means the folder
    sits at the project root. `path` is the denormalized full path including
    leading + trailing slashes (e.g. ``/Acme/q1/``)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    parent_folder_id: UUID | None
    name: str
    path: str
    created_at: datetime
    updated_at: datetime
