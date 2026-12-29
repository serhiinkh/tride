from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from api.dto.store_file import StoreFileDTO


class FileDTO(BaseModel):
    """A file uploaded to a project. `attachments` lists every StoreFile that
    references this file (length 1 today; length N when multi-store-per-project
    arrives)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    folder_id: UUID | None = None
    folder_path: str = "/"
    folder_display_path: str = "/"
    filename: str
    mime_type: str
    byte_size: int
    sha256: str
    storage_key: str
    source_type: str = "direct_upload"
    source_provider: str | None = None
    external_id: str | None = None
    created_at: datetime
    archived_at: datetime | None = None
    attachments: list[StoreFileDTO] = []
    tags: list[str] = Field(default_factory=list)
    document_kind: str | None = None
    note_count: int = 0
    # Anyone with the link can open it at its source.
    is_public: bool = False
