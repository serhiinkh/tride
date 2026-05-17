from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class FolderDTO(BaseModel):
    """A folder inside a project. `parent_folder_id IS NULL` means the folder
    sits at the project root. `path` is an internal, id-based subtree key;
    `display_path` is the human-readable breadcrumb path."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    parent_folder_id: UUID | None
    name: str
    path: str
    display_path: str = "/"
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None
