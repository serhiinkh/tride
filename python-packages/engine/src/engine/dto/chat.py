from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class CitationDTO(BaseModel):
    """A snapshot of one chunk the LLM was shown when generating an
    assistant message. Stored denormalized on the message so the citation
    survives even if the source chunk is later edited or re-ingested."""

    chunk_id: UUID
    file_id: UUID
    store_file_id: UUID
    filename: str
    folder_path: str = "/"
    page_no: int | None
    content: str
    score: float


class ChatMessageDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    chat_id: UUID
    role: Literal["user", "assistant"]
    content: str
    citations: list[CitationDTO] | None = None
    created_at: datetime


class ChatDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    user_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
